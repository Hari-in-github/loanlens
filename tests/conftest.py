import os
import sys

# Tests never call the model API: the key is blanked before anything reads .env (settings keeps an
# environment value over the file's), so a test that forgets the fake model fails instead of spending.
os.environ["GEMINI_API_KEY"] = ""
os.environ["GOOGLE_API_KEY"] = ""

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
