#!/bin/bash
# Install the SheetSage pieces missing from PyTorch-2.0.0.
# Do not install SheetSage2/requirements.txt. That file would replace torch.
set -u
PY=/home/ma-user/anaconda3/envs/PyTorch-2.0.0/bin/python
if [ ! -x "$PY" ]; then
  echo "missing $PY"
  exit 1
fi
echo "python $PY"
"$PY" -m pip install --disable-pip-version-check mir_eval==0.8.2 pretty_midi==0.2.10 mido==1.3.3 soundfile
"$PY" -c "import mir_eval.chord, pretty_midi, mido, soundfile; print('pkgs_ok')"
