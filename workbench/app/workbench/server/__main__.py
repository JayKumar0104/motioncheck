"""python -m workbench.server: the server without the care of bin/motioncheck-app for its environment (development)."""
import sys

from .channel import server_main

sys.exit(server_main())
