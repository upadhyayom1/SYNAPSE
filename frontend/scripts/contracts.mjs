import fs from 'node:fs/promises';
import openapiTS from 'openapi-typescript';
import { compile } from 'json-schema-to-typescript';
const api = JSON.parse(await fs.readFile('../contracts/openapi.json', 'utf8'));
const events = JSON.parse(await fs.readFile('../contracts/events.schema.json', 'utf8'));
const outputs = {
  'api.d.ts': await openapiTS(api),
  'events.d.ts': await compile(events, 'DebateWireEvent', { bannerComment: '/* Generated from contracts/events.schema.json. Do not edit. */' }),
  'events.json': JSON.stringify(events, null, 2) + '\n',
  'defaults.json': JSON.stringify(JSON.parse(await fs.readFile('../contracts/examples.json', 'utf8')).createDebate, null, 2) + '\n',
  'eventNames.ts': '// Generated from the canonical SSE contract.\nexport const eventNames = ' + JSON.stringify(events.oneOf.map(e => e.properties.type.const)) + ' as const;\n',
};
for (const [name, content] of Object.entries(outputs)) {
  const path = `src/contracts/generated/${name}`;
  if (process.argv.includes('--check')) {
    if (await fs.readFile(path, 'utf8').catch(() => '') !== content) throw new Error(`Contract drift: ${path}`);
  } else await fs.writeFile(path, content);
}
