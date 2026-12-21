import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.main import app
schema=app.openapi()
output=Path(__file__).resolve().parents[1]/'frontend/openapi.json'
output.write_text(json.dumps(schema,ensure_ascii=False,indent=2)+'\n')
