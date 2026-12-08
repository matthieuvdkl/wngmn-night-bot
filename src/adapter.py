
import sys, os
from pathlib import Path
sys.path.insert(0, '/Users/admin/.hermes/cache/wngmn-nightbot/src')
import code_scanner as cs
cs.REPO_ROOT = Path('/Users/admin/.hermes/cache/covershift-box')
cs.main()
