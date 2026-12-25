"""App Store watcher compatible with the existing version history and templates."""
import json
import re

from common import DRY, LIB, Unavailable, get, notify, run


def lookup(country, app_id):
    url = (f"https://apps.apple.com/api/apps/v1/catalog/{country}/apps/{app_id}"
           "?platform=iphone&additionalPlatforms=appletv%2Cipad%2Ciphone%2Cmac%2CrealityDevice%2Cwatch"
           "&extend=expectedReleaseDateDisplayFormat,versionHistory")
    try:
        data = get(url, "Referer: https://apps.apple.com", "authorization: Bearer")
    except Unavailable as exc:
        if str(exc).startswith("HTTP 404 "):
            return None
        raise
    try:
        entry = json.loads(data)["data"][0]
        app = entry["attributes"]
        ios = app["platformAttributes"]["ios"]
        release = ios["versionHistory"][0]
        offer = ios["offers"][0]
        price = offer["priceString"]
        if not isinstance(price, str) or not price:
            raise ValueError
        price = f"{offer['currencyCode']} {price}" if re.search("[1-9]", price) else None
        version = release["versionDisplay"]
        build = int(release["externalVersionId"])
        if (str(entry["id"]) != app_id or not ios["bundleId"] or not app["name"]
                or not isinstance(version, str) or not version or not build):
            raise ValueError
        return dict(status=0, id=int(app_id), bundle=ios["bundleId"], name=app["name"],
                    version=version, version_id=build, version_release_timestamp=release["releaseTimestamp"],
                    price=price, image=ios["artwork"]["url"].rsplit("/", 1)[0] + "/100x100bb.jpg")
    except (IndexError, TypeError, KeyError, ValueError, AttributeError) as exc:
        raise Unavailable("invalid App Store response") from exc


def send(cfg, event, entry, old=None):
    values = {k: str(entry[k]) if entry[k] is not None else "null"
              for k in ("name", "bundle", "price", "version", "version_id", "id")}
    values["id"] = "id" + values["id"]
    if old:
        for key in ("version", "price"):
            before = str(old[key]) if old[key] is not None else "null"
            if before != values[key]:
                values[key] = before + " -> " + values[key]

    template = cfg["message"][event].replace("\\n", "\n")
    notify(re.sub(r"app_(version_id|name|bundle|price|version|id)", lambda m: values[m[1]], template))


def confirmations(path, candidate):
    # Legacy .up counters contained a number only. Restart if the candidate differs.
    previous = path.read_text().strip() if path.exists() else ""
    prefix = f"{candidate}:" if candidate else ""
    count = int(previous[len(prefix):]) if previous.startswith(prefix) and previous[len(prefix):].isdigit() else 0
    if count >= 9:
        return True
    if not DRY:
        path.write_text(f"{prefix}{count + 1}")
    return False


def check(cfg):
    country, app_id = re.search(r"apps\.apple\.com/([a-z]{2})/app/(?:[^/]+/)?id(\d+)", cfg["url"]).groups()
    name = f"{app_id}_{country}"
    path = LIB / f"Caches/com.nan.cac/{name}.js"
    removed, rollback = path.with_suffix(".del"), path.with_suffix(".up")
    history = LIB / f"Record/com.nan.cac/{name}.csv"
    old = json.loads(path.read_text()) if path.exists() else None
    try:
        entry = lookup(country, app_id)
    except Unavailable:
        if not DRY:
            removed.unlink(missing_ok=True)
            rollback.unlink(missing_ok=True)
        raise
    if entry is None:
        if not DRY:
            rollback.unlink(missing_ok=True)
        if old and confirmations(removed, ""):
            send(cfg, "del", old)
            if not DRY:
                for file in (path, removed, rollback):
                    file.unlink(missing_ok=True)
        raise Unavailable("App Store 404" if not old else "App Store 404, checking removal")
    print(cfg["name"], entry["version"], entry["version_id"])
    if not DRY:
        path.parent.mkdir(parents=True, exist_ok=True)
        history.parent.mkdir(parents=True, exist_ok=True)
        removed.unlink(missing_ok=True)
    records = history.read_text().splitlines() if history.exists() else ["Version,id"]
    row = f"{entry['version']},{entry['version_id']}"
    if row not in records:
        records.append(row)
    if not old:
        send(cfg, "cache", entry)
    elif str(old["version"]) != entry["version"] or old["price"] != entry["price"]:
        if records[-1] != row and not confirmations(rollback, entry["version_id"]):
            print("Waiting for confirmation of previously seen version")
            return
        send(cfg, "up", entry, old)
    elif str(old["version"]) == entry["version"]:
        entry["version"] = old["version"]
    if not DRY:
        rollback.unlink(missing_ok=True)
        path.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n")
        history.write_text("\n".join(records) + "\n")


if __name__ == "__main__":
    run(check)
