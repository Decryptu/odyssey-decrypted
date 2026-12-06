"""Check mdietz94/smo_archipelago for new commits, open issues, and open PRs."""
import json
import sys
import urllib.request

REPO = "mdietz94/smo_archipelago"
HEADERS = {"User-Agent": "odyssey-decrypted-upstream-checker"}


def fetch_json(path: str):
    url = f"https://api.github.com/repos/{REPO}/{path}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    head = fetch_json("commits/main")
    releases = fetch_json("releases?per_page=5")
    items = fetch_json("issues?state=open&per_page=100")

    issues = [i for i in items if "pull_request" not in i]
    prs = [i for i in items if "pull_request" in i]

    print(f"Upstream: https://github.com/{REPO}")
    print(f"HEAD main: {head['sha'][:10]} ({head['commit']['committer']['date']})")
    print(f"  {head['commit']['message'].splitlines()[0]}")
    if releases:
        latest = releases[0]
        print(f"Latest release: {latest['tag_name']} ({latest['published_at']})")

    print(f"\nOpen issues ({len(issues)}):")
    if not issues:
        print("  (none)")
    for i in issues:
        print(f"  #{i['number']}: {i['title']} — {i['html_url']}")

    print(f"\nOpen PRs ({len(prs)}):")
    if not prs:
        print("  (none)")
    for p in prs:
        print(f"  #{p['number']}: {p['title']} — {p['html_url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
