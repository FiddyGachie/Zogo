SCHEMA = "app_home"

def table(name: str) -> str:
    return f"{SCHEMA}.{name}"
