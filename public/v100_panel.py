"""Status panel for the V100 machines and the H200 box (the H200 sets YUE2_STANDALONE=1).

Bind to localhost and open it through an SSH tunnel. The code lives in public/panelapp/; this file stays
the entry point because the start scripts and the diagnostics look for `v100_panel.py`.
"""
from panelapp.server import main

if __name__ == "__main__":
    main()
