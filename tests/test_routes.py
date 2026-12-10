"""Our api.php endpoints must not be swallowed by FPP's own /api/plugin/... routes.

FPP's router (limonade) makes every ":param" segment optional and tries FPP's
routes before plugin routes, so e.g. FPP's PUT /plugin/:RepoName/settings/:SettingName
also matches PUT /plugin/<us>/settings. fixtures/fpp_plugin_routes.txt is a
copy of FPP 10's /plugin routes (www/api/index.php).
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLUGIN = "fpp-paint-my-house"


def limonade_pattern(path):
    """Python copy of limonade route_build() for plain, :named, * and ** segments."""
    parts = []
    for elt in path.split("/"):
        if not elt:
            continue
        if elt == "**":
            parts.append(r"(?:/(.*))?")
        elif elt == "*" or elt.startswith(":"):
            parts.append(r"(?:/([^\/]*))?")
        else:
            parts.append("/" + re.escape(elt))
    return re.compile("^" + "".join(parts) + r"(?:/*?)?$", re.I)


def fpp_routes():
    with open(os.path.join(HERE, "fixtures", "fpp_plugin_routes.txt")) as f:
        return [line.split(None, 1) for line in f.read().split("\n") if line.strip()]


def our_routes():
    src = open(os.path.join(ROOT, "api.php")).read()
    return re.findall(r"'method' => '(\w+)', 'endpoint' => '([^']+)'", src)


def test_limonade_copy_matches_known_behaviour():
    p = limonade_pattern("/plugin/:RepoName/settings/:SettingName")
    assert p.match(f"/plugin/{PLUGIN}/settings")  # the bug this file guards against
    assert p.match(f"/plugin/{PLUGIN}/settings/x")
    assert not p.match(f"/plugin/{PLUGIN}/config")


def test_no_endpoint_is_shadowed_by_fpp():
    routes = our_routes()
    assert len(routes) >= 10
    clashes = []
    for method, ep in routes:
        sample = f"/plugin/{PLUGIN}/" + re.sub(r":\w+", "save", ep)
        for fm, fpath in fpp_routes():
            if fm.upper() == method and limonade_pattern(fpath).match(sample):
                clashes.append(f"{method} {sample} is caught by FPP's {fm.upper()} {fpath}")
    assert not clashes, "\n".join(clashes)


def test_pages_call_only_registered_endpoints():
    registered = {(m, re.sub(r":\w+", "*", ep)) for m, ep in our_routes()}
    for js in ("www/owner.js", "www/owner-songs.js", "www/sign.js"):
        src = open(os.path.join(ROOT, js)).read()
        for method, path in re.findall(r'req\("(GET|POST|PUT|DELETE)", "([^"]+)"', src):
            path = re.sub(r"/[a-z]+$", "/*", path) if path.startswith("looks/") else path
            assert (method, path) in registered, f"{js} calls {method} {path}, which api.php doesn't register"
