import os

root_dir = "C:\\Users\\papad\\Desktop\\JarvisProjects\\binance_telegram_bot"

keywords = ["if df", "df_spot", "return df"]

for subdir, _, files in os.walk(root_dir):
    if ".venv" in subdir:
        continue
    for file in files:
        if file.endswith(".py"):
            path = os.path.join(subdir, file)
            with open(path, "r", encoding="utf-8") as f:
                for i, line in enumerate(f, start=1):
                    for kw in keywords:
                        if kw in line:
                            print(f"{path}:{i} -> {line.strip()}")
