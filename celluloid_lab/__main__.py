import os

import torch

# torch would otherwise claim every core for the local emu-sv runs; keep the server responsive.
torch.set_num_threads(int(os.environ.get("CELLULOID_LAB_THREADS", "2")))

from .server import main  # noqa: E402

main()
