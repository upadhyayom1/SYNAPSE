import time
from backend.app.navigation.grid import GridEnvironment, MovementMode
from backend.app.navigation.algorithms import DStarLite

def run():
    env = GridEnvironment(rows=3, cols=3, movement=MovementMode.FOUR_DIRECTIONS)
    algo = DStarLite()
    res1 = algo(env, (0,0), (2,2))
    print('first', res1.found, res1.path)
    env.add_obstacle((1,1))
    res2 = algo(env, (0,0), (2,2))
    print('second', res2.found, res2.path)

if __name__ == '__main__':
    run()
