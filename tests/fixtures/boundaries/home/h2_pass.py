SCHEMA = "app_platform"

def table(name: str) -> str:
    return f"{SCHEMA}.{name}"
