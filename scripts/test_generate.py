from app.utils.pdf import generate_spa_pdf
from pathlib import Path
import json

# Your request JSON (paste or load from file)
with open("tests/request.json", "r", encoding="utf-8") as f:
    request_json = f.read()

data = json.loads(request_json)

generate_spa_pdf("templates/1.pdf", "output.pdf", data)
print("PDF generated → output.pdf")
