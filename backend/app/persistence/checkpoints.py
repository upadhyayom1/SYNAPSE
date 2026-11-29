"""LangGraph's async saver protocol backed by core Redis hash commands."""

import base64
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
    writes_sort_key,
)

from app.persistence.live import IntegrityError, LiveStore
from app.repositories.platform import canonical


class RedisCheckpointSaver(BaseCheckpointSaver[int]):
    """Per-run checkpoints, parent links and pending writes under the execution fence."""

    def __init__(self, store: LiveStore, session_id: str, fence: str):
        super().__init__()
        self.store = store
        self.session_id = session_id
        self.fence = fence
        self.key = store.key("debate", session_id, "checkpoints")

    def namespace(self, config):
        settings = config["configurable"]
        if settings["thread_id"] != self.session_id:
            raise IntegrityError("Checkpoint belongs to a different run.")
        return canonical(settings.get("checkpoint_ns", ""))

    def qualified(self, config, checkpoint_id):
        return {
            "configurable": {
                "thread_id": self.session_id,
                "checkpoint_ns": config["configurable"].get("checkpoint_ns", ""),
                "checkpoint_id": checkpoint_id,
            }
        }

    def encode(self, value):
        tag, data = self.serde.dumps_typed(value)
        return [tag, base64.b64encode(data).decode("ascii")]

    def decode(self, value):
        return self.serde.loads_typed((value[0], base64.b64decode(value[1])))

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        ns = self.namespace(config)
        checkpoint_id = get_checkpoint_id(config)
        if checkpoint_id is None:
            checkpoint_id = await self.store.redis.hget(self.key, f"{ns}:latest")
        if checkpoint_id is None:
            return None
        row, pending = await self.store.redis.hmget(
            self.key, f"{ns}:c:{checkpoint_id}", f"{ns}:w:{checkpoint_id}"
        )
        if row is None:
            return None
        checkpoint, metadata, parent = json.loads(row)
        entries = sorted(
            json.loads(pending or "{}").values(),
            key=lambda w: writes_sort_key(w[4], w[0], w[1]),
        )
        return CheckpointTuple(
            config=self.qualified(config, checkpoint_id),
            checkpoint=self.decode(checkpoint),
            metadata=self.decode(metadata),
            parent_config=self.qualified(config, parent) if parent else None,
            pending_writes=[(w[0], w[2], self.decode(w[3])) for w in entries],
        )

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        if config is None:
            config = {"configurable": {"thread_id": self.session_id}}
        ns = self.namespace(config)
        upper = get_checkpoint_id(before) if before else None
        selected = get_checkpoint_id(config)
        prefix = f"{ns}:c:"
        keys = await self.store.redis.hkeys(self.key)
        for key in sorted(keys, reverse=True):
            if not key.startswith(prefix):
                continue
            checkpoint_id = key.removeprefix(prefix)
            if (selected and selected != checkpoint_id) or (upper and checkpoint_id >= upper):
                continue
            if limit is not None and limit <= 0:
                break
            item = await self.aget_tuple(self.qualified(config, checkpoint_id))
            if item and all(item.metadata.get(k) == v for k, v in (filter or {}).items()):
                yield item
                if limit is not None:
                    limit -= 1

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        ns = self.namespace(config)
        checkpoint_id = checkpoint["id"]
        key = f"{ns}:c:{checkpoint_id}"
        latest_key = f"{ns}:latest"
        value = canonical(
            [
                self.encode(checkpoint),
                self.encode(get_checkpoint_metadata(config, metadata)),
                get_checkpoint_id(config),
            ]
        )

        async def put(pipe, state_key, lease, state):
            existing, latest = await pipe.hmget(self.key, key, latest_key)
            if existing is not None and existing != value:
                raise IntegrityError("Checkpoint content differs for the same ID.")
            updates = {key: value}
            if latest is None or checkpoint_id > latest:
                updates[latest_key] = checkpoint_id
            pipe.multi()
            pipe.hset(self.key, mapping=updates)
            await pipe.execute()

        await self.store.fenced("debate", self.session_id, self.fence, put, self.key)
        return self.qualified(config, checkpoint_id)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        ns = self.namespace(config)
        key = f"{ns}:w:{get_checkpoint_id(config)}"
        updates = [
            (WRITES_IDX_MAP.get(ch, i), ch, self.encode(value))
            for i, (ch, value) in enumerate(writes)
        ]

        async def put(pipe, state_key, lease, state):
            pending = json.loads(await pipe.hget(self.key, key) or "{}")
            for index, channel, value in updates:
                identity = canonical([task_id, index])
                if index < 0 or identity not in pending:
                    pending[identity] = [task_id, index, channel, value, task_path]
            pipe.multi()
            pipe.hset(self.key, key, canonical(pending))
            await pipe.execute()

        await self.store.fenced("debate", self.session_id, self.fence, put, self.key)
