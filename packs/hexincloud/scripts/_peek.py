import re
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir
t = (workspace_dir() / "browser" / "artifacts" / "requisition-create-submit-20261105-202823-886" / "page.html").read_text(encoding="utf-8")
print("\n".join(re.findall(r'placeholder="[^"]{0,60}"', t)[:50]))
print("---labels---")
for m in re.findall(r'filter-label[^>]*>.{0,80}', t)[:20]:
    print(m[:120])
