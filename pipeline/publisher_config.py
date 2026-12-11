#!/usr/bin/env python3
"""publisher_config.py PROJECT REPO_SLUG OLD_CONFIG : make the publisher's per-project config and projects.toml.

Run by the OWNER (agents are denied every file it reads or writes). It reads, and never prints:
  - the new App's credentials file in the factory checkout's home (made by app_manifest_flow.py);
  - OLD_CONFIG, the project's current admission config (its read tokens, Dropbox source and review authorities).
It finds the App's installation on REPO_SLUG with an App JWT, then writes, owner-only:
  <service home>/keys/app.pem                    a copy of the App's private key (the unit's sandbox sees only
                                                  the service home)
  <service home>/projects/PROJECT/config.json   the old config's fields with the new App's id, installation, key
                                                  path and bot login
  <service home>/projects.toml                   PROJECT in mode "shadow" (left alone when PROJECT is already listed)
It prints only non-secret facts: the App slug, the ids and the files written.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publisher_projects  # noqa: E402

FACTORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the checkout this file is in
SERVICE = os.path.expanduser("~/.local/share/software-factory/publisher")
COPIED = ("repository", "repository_id", "github_read_token", "review_public_key", "execution_public_key")
DROPBOX = ("dropbox_read_token", "dropbox_local_path")  # exactly one, as the publisher's config requires


def factory_home():
    out = subprocess.run([sys.executable, "-I", os.path.join(FACTORY, "pipeline", "profile.py"), "home", "--worktree",
                          FACTORY], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def installation_id(app_id, pem_path, slug):
    sys.path.insert(0, FACTORY)
    from runner.admission.credentials import app_jwt
    with open(pem_path, "rb") as handle:
        token = app_jwt(app_id, handle.read(), int(time.time()))
    request = urllib.request.Request("https://api.github.com/repos/%s/installation" % slug, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)["id"]


def write_private(path, text):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(path + ".tmp", path)


def read_old(old_path, slug):
    """The fields of the old admission config that carry over (a refusal names what is missing, never a value)."""
    with open(os.path.expanduser(old_path), encoding="utf-8") as handle:
        old = json.load(handle)
    missing = [name for name in COPIED if name not in old]
    if missing:
        sys.exit("the old config lacks: " + ", ".join(missing))
    if old["repository"] != slug:
        sys.exit("the old config is for another repository")
    config = {name: old[name] for name in COPIED}
    config.update({name: old[name] for name in DROPBOX if name in old})
    if old.get("gate_cache"):
        config["gate_cache"] = old["gate_cache"]  # the hooks' cache, bound read-only into the unit (optional)
    if len([name for name in DROPBOX if name in config]) != 1:
        sys.exit("the old config must hold exactly one of " + " or ".join(DROPBOX))
    return config


def add_project(current, project, slug, repository_id, branch="next"):
    """projects.toml text with PROJECT in shadow mode appended, or `current` unchanged when it is already listed."""
    if 'name = "%s"' % project in current:
        return current
    text = current + ('[[project]]\nname = "%s"\nrepository = "%s"\nrepository_id = %d\nbranch = %s\nmode = "shadow"\n'
                      % (project, slug, int(repository_id), json.dumps(branch)))
    try:
        publisher_projects.check(text)
    except publisher_projects.Invalid as error:
        sys.exit(str(error))
    return text


def main(project, slug, old_path, service=None, find=installation_id, home=None, branch="next"):
    """`service`, `find` (the installation lookup) and `home` (the App's credentials folder) are passed in by a test."""
    service = service or SERVICE
    home = home or factory_home()
    with open(os.path.join(home, "app-credentials.json"), encoding="utf-8") as handle:
        app = json.load(handle)
    pem = os.path.join(home, "keys", "app.private-key.pem")
    config = read_old(old_path, slug)
    os.makedirs(service, mode=0o700, exist_ok=True)
    os.chmod(service, 0o700)
    key = os.path.join(service, "keys", "app.pem")  # the unit's sandbox sees only the service home
    with open(pem, encoding="utf-8") as handle:
        write_private(key, handle.read())
    config.update(app_id=app["app_id"], installation_id=find(app["app_id"], pem, slug), private_key_file=key,
                  bot_login=app["slug"] + "[bot]")
    toml = os.path.join(service, "projects.toml")
    current = open(toml, encoding="utf-8").read() if os.path.exists(toml) else ""
    text = add_project(current, project, slug, config["repository_id"], branch)  # refuses before any write
    target = os.path.join(service, "projects", project, "config.json")
    write_private(target, json.dumps(config, indent=2) + "\n")
    publisher_projects.rewrite_projects(service, text)
    print("App %s (id %s), installation %s on %s" % (app["slug"], app["app_id"], config["installation_id"], slug))
    print("wrote %s and %s (mode shadow)" % (target, toml))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
