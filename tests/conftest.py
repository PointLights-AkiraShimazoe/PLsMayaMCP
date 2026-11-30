import os
import sys

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "fake_maya"))
sys.path.insert(0, os.path.join(HERE, "..", "maya", "scripts"))
sys.path.insert(0, os.path.join(HERE, "..", "server", "src"))
