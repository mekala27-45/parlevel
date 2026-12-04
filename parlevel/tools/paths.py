"""Where the Toolbox tools files live."""

from pathlib import Path

HERE = Path(__file__).resolve().parent
READ_TOOLS = HERE / "tools.yaml"
WRITE_TOOLS = HERE / "tools-write.yaml"
