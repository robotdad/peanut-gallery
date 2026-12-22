"""Bootstrap a single app. Run as root with a private, operator-reviewed JSON file."""
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def web_settings(config):
    """Keep the browser authority independent of the optional private listener."""
    origin = config["origin"]
    require(re.fullmatch(r"https://[a-z0-9.-]+(?::[1-9][0-9]{0,4})?", origin),
            "Expected https://hostname with an optional port")
    url = urlsplit(origin)
    require(all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in url.hostname.split(".")), "Invalid hostname")
    if url.port == 443:
        url = urlsplit("https://" + url.hostname)
    lan = ipaddress.IPv4Network(config["lan"])
    require(lan.is_private, "Use a private network")
    proxy = config.get("reverse_proxy")
    if proxy is None:
        ip = ipaddress.IPv4Address(config["ip"])
        require(ip in lan, "Listener must be in the private network")
        port = url.port or 443
        transport = f"""ssl_certificate /etc/{config['app']}/site.crt;
        ssl_certificate_key /etc/{config['app']}/site.key;
        ssl_protocols TLSv1.2 TLSv1.3;"""
    else:
        require(isinstance(proxy, dict) and set(proxy) == {"listen_ip", "listen_port", "trusted_ip"},
                "reverse_proxy requires listen_ip, listen_port and trusted_ip")
        ip = ipaddress.IPv4Address(proxy["listen_ip"])
        peer = ipaddress.IPv4Address(proxy["trusted_ip"])
        require(all(addr.is_private and not addr.is_unspecified and not addr.is_reserved
                    for addr in (ip, peer)), "Specify individual local addresses")
        port = proxy["listen_port"]
        require(type(port) is int and 1 <= port <= 65535, "Invalid proxy listener port")
        # Check the socket peer before applying the LAN policy to the restored client.
        transport = f"""set_real_ip_from {peer};
        real_ip_header X-Forwarded-For;
        if ($realip_remote_addr != "{peer}") {{ return 403; }}
        if ($remote_addr = "{peer}") {{ return 403; }}
        absolute_redirect off;"""
    return dict(ORIGIN=url.geturl(), NAME=url.hostname, HOST=url.netloc, LAN=lan,
                LISTEN=f"{ip}:{port}" + (" ssl" if proxy is None else ""),
                TRANSPORT=transport,
                BIND_CAP=" CAP_NET_BIND_SERVICE" if port < 1024 else "",
                BIND_ARGS="--inh-caps=+net_bind_service --ambient-caps=+net_bind_service " if port < 1024 else "")


def install(config):
    import pwd

    require(os.getuid() == 0, "Needs a host administrator")
    name = config["app"]
    require(re.fullmatch("[a-z][a-z0-9-]{1,40}", name), "Invalid slug")
    require(re.fullmatch("[A-Za-z0-9 -]{1,48}", config["title"]), "Invalid title")
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", config["repo"]), "Invalid repository")
    web_config = web_settings(config)
    origin = web_config["ORIGIN"]
    auth, web, app = (int(config[k + "_uid"]) for k in ("auth","web","app"))
    require(min(auth,web,app)>0 and len({auth,web,app})==3, "Use different unprivileged users")
    base = Path("/etc") / name
    local = Path(config["local"])
    require(local.is_absolute() and not base.exists() and not local.exists(), "Fresh app and data paths required")
    update = base / "update"
    sockets, state = local/"sockets", local/"login"
    accounts = config["accounts"]
    admins = config["admins"]
    require(admins and set(admins)<=accounts.keys(), "Invalid admins")
    require(all(re.fullmatch("[a-z][a-z0-9_-]{0,47}", k) and re.fullmatch("[A-Za-z0-9_-]+", v)
                for k,v in accounts.items()), "Use simple account names")
    users = {k:pwd.getpwnam(v) for k,v in accounts.items()}
    require(len({p.pw_uid for p in users.values()})==len(users) and
            all(p.pw_uid not in {0,app,auth,web} for p in users.values()), "Invalid account UID")
    require(re.fullmatch("[a-fA-F0-9]{64}",config["certificate_sha256"]), "Expected verified UGOS pin")
    direct_tls = config.get("reverse_proxy") is None
    for key in (("cert","key","signer","libs") if direct_tls else ("signer","libs")):
        require(Path(config[key]).exists(), "Missing "+key)
    values = dict(APP=name,TITLE=config["title"],REPO=config["repo"],
                  AUTH_UID=auth,WEB_UID=web,APP_UID=app,
                  SOCKETS=sockets,STATE=state,LOCAL=local)
    for key, value in config.get("mounts",{}).items():
        require(key not in values and key not in web_config and Path(value).is_absolute() and Path(value).is_dir(), "Bad mount")
        values[key]=value
    require(all(re.fullmatch(r"[A-Za-z0-9.:/ _-]+", str(v)) for v in values.values()), "Invalid template value")

    values.update(web_config)
    mark = HERE.parents[1] / "public" / "mark.svg"
    values["BRAND_MARK"] = mark.read_text(encoding="utf-8") if mark.is_file() else ""
    values["HOUSE_THEME"] = (HERE / "house-theme.html").read_text(encoding="utf-8")

    def render(filename):
        return re.sub(r"@([A-Z_]+)@", lambda m:str(values[m[1]]),(HERE/filename).read_text())

    def put(path, data, mode=0o644, group=0):
        with path.open("x") as stream:
            stream.write(data if isinstance(data,str) else json.dumps(data))
        os.chown(path,0,group)
        path.chmod(mode)

    def directory(path, owner=0, group=0, mode=0o700):
        path.mkdir()
        os.chown(path,owner,group)
        path.chmod(mode)

    os.umask(0o027)
    directory(base,mode=0o755)
    directory(update,group=auth,mode=0o2751)
    directory(local)
    directory(sockets,app,web,0o710)
    directory(local/"data",app,web)
    directory(state,auth,auth)
    for p in users.values():
        home = Path(p.pw_dir)
        require(home==Path("/home")/p.pw_name and home.is_dir(), "Check member home")
        folder = home/config["title"]
        if not folder.exists():
            directory(folder,p.pw_uid,p.pw_gid)
        require(folder.is_dir() and not folder.is_symlink() and folder.stat().st_uid==p.pw_uid
                and not folder.stat().st_mode & 0o077, "Check recovery folder ownership")
    for filename in ("auth.py","nas.py","deliver.py","check.py","login.html","updates.html"):
        put(base/filename,render(filename))
    put(base/"nginx.conf",render("nginx.conf.in"))
    if direct_tls:
        put(base/"site.crt",Path(config["cert"]).read_text())
        put(base/"site.key",Path(config["key"]).read_text(),0o640,web)
    shutil.copytree(config["libs"],base/"libs")
    put(base/"auth.json",dict(title=config["title"],origin=origin,accounts=accounts,update_admins=admins,
        uids={k:p.pw_uid for k,p in users.items()},certificate_sha256=config["certificate_sha256"]),0o640,auth)
    put(local/"app.json",dict(origin=origin,members={k:dict(name=v,owner=k in admins)
        for k,v in accounts.items()}),0o640,web)
    put(update/"signers","release "+" ".join(Path(config["signer"]).read_text().split()[:2])+"\n",0o600)
    put(update/"host.json",dict(project=name,local=str(local),preflight=config["preflight"]),0o600)
    put(update/"status.json",dict(current=None,channel="preview",history=[],phase="Initializing",nextCheck=0),0o640,auth)
    put(update/"companion.py",render("companion.py"),0o600)
    put(update/"compose.yaml",render("../compose.yaml"),0o600)
    for f in ("Dockerfile","Dockerfile.dockerignore"):
        put(update/f,(HERE.parent/f).read_text(),0o600)
    put(update/"updating","")
    for f in ("auth.socket","auth.service","web.service","update.service","update.timer",
              "update.path","code.service","code.socket"):
        suffix=f.replace("code.","code@.")
        put(Path("/etc/systemd/system")/(name+"-"+suffix),render(f))
    subprocess.run(["systemctl","daemon-reload"],check=True)
    print("Installed host templates. Bootstrap the signed release before enabling the services.")


if __name__=="__main__":
    install(json.loads(Path(sys.argv[1]).read_text()))
