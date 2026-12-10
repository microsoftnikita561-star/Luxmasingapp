"""CS2 dedicated server manager (Windows-first, also works on Linux).

Installs everything into the project's own ``server/`` folder and never
touches the Steam client installation of the game:

  server/steamcmd/          SteamCMD (from Valve's CDN)
  server/cs2/               CS2 dedicated server (app 730, anonymous login)
  server/cs2/game/csgo/addons/metamod            Metamod:Source 2.x
  server/cs2/game/csgo/addons/counterstrikesharp CounterStrikeSharp (with runtime)
  .../counterstrikesharp/plugins/PhantomAI        our plugin

Every step reports exactly what it did; failures carry the manual fallback.
"""
from __future__ import annotations

import io
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

from ..util.config import Config

log = logging.getLogger("phantom.server")

STEAMCMD_WIN = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd.zip"
STEAMCMD_LINUX = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz"
MMS_LATEST = "https://mms.alliedmods.net/mmsdrop/2.0/mmsource-latest-{os}"
MMS_DROP = "https://mms.alliedmods.net/mmsdrop/2.0/{name}"
CSS_RELEASES = "https://api.github.com/repos/roflmuffin/CounterStrikeSharp/releases/latest"
METAMOD_LINE = "\t\t\tGame\tcsgo/addons/metamod"
UA = {"User-Agent": "phantom-ai-installer"}


def _is_win() -> bool:
    return platform.system() == "Windows"


def _get(url: str, timeout: float = 120) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class ServerManager:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.root = Path(cfg.server_dir)
        self.cs2 = self.root / "cs2"
        self.csgo = self.cs2 / "game" / "csgo"
        self.proc: subprocess.Popen | None = None
        self.log_file = Path(cfg.logs_dir) / "cs2_server.log"

    # ---------------------------------------------------------------- state
    def paths(self) -> dict:
        exe = self.cs2 / "game" / "bin" / ("win64/cs2.exe" if _is_win() else "linuxsteamrt64/cs2")
        return {
            "steamcmd": str(self.root / "steamcmd" / ("steamcmd.exe" if _is_win() else "steamcmd.sh")),
            "cs2_exe": str(exe),
            "metamod": str(self.csgo / "addons" / "metamod"),
            "css": str(self.csgo / "addons" / "counterstrikesharp"),
            "plugin": str(self.csgo / "addons" / "counterstrikesharp" / "plugins" / "PhantomAI" / "PhantomAI.dll"),
            "gameinfo": str(self.csgo / "gameinfo.gi"),
        }

    def status(self) -> dict:
        p = self.paths()
        st = {k: Path(v).exists() for k, v in p.items()}
        gi = Path(p["gameinfo"])
        st["metamod_in_gameinfo"] = gi.exists() and "csgo/addons/metamod" in gi.read_text(encoding="utf-8", errors="ignore")
        st["running"] = self.proc is not None and self.proc.poll() is None
        st["pid"] = self.proc.pid if st["running"] else None
        st["paths"] = p
        st["installed"] = all(st[k] for k in ("cs2_exe", "metamod", "css", "plugin")) and st["metamod_in_gameinfo"]
        return st

    # -------------------------------------------------------------- install
    def install_steamcmd(self) -> str:
        d = self.root / "steamcmd"
        d.mkdir(parents=True, exist_ok=True)
        if Path(self.paths()["steamcmd"]).exists():
            return "steamcmd already present"
        if _is_win():
            zipfile.ZipFile(io.BytesIO(_get(STEAMCMD_WIN))).extractall(d)
        else:
            import tarfile

            tarfile.open(fileobj=io.BytesIO(_get(STEAMCMD_LINUX)), mode="r:gz").extractall(d)
        return f"steamcmd installed to {d}"

    def install_cs2(self, validate: bool = False) -> str:
        """Downloads/updates the CS2 dedicated server (~35+ GB)."""
        self.cs2.mkdir(parents=True, exist_ok=True)
        cmd = [self.paths()["steamcmd"], "+force_install_dir", str(self.cs2.resolve()), "+login", "anonymous",
               "+app_update", "730"] + (["validate"] if validate else []) + ["+quit"]
        log.info("running %s", " ".join(cmd))
        r = subprocess.run(cmd, capture_output=True, text=True)
        tail = (r.stdout or "")[-2000:]
        if "Success! App '730'" not in (r.stdout or "") and not Path(self.paths()["cs2_exe"]).exists():
            raise RuntimeError("steamcmd did not report success:\n" + tail)
        return "CS2 dedicated server is up to date"

    def install_metamod(self) -> str:
        os_name = "windows" if _is_win() else "linux"
        name = _get(MMS_LATEST.format(os=os_name)).decode().strip()
        if not re.match(r"^mmsource-[\w.\-]+\.(zip|tar\.gz)$", name):
            raise RuntimeError(f"unexpected Metamod drop name {name!r}; download manually from https://www.metamodsource.net/downloads.php?branch=dev")
        data = _get(MMS_DROP.format(name=name))
        if name.endswith(".zip"):
            zipfile.ZipFile(io.BytesIO(data)).extractall(self.csgo)
        else:
            import tarfile

            tarfile.open(fileobj=io.BytesIO(data), mode="r:gz").extractall(self.csgo)
        return f"Metamod {name} extracted"

    def patch_gameinfo(self) -> str:
        gi = Path(self.paths()["gameinfo"])
        if not gi.exists():
            raise RuntimeError("gameinfo.gi not found: install the CS2 server first")
        text = gi.read_text(encoding="utf-8")
        if "csgo/addons/metamod" in text:
            return "gameinfo.gi already loads Metamod"
        backup = gi.with_suffix(".gi.phantom_backup")
        if not backup.exists():
            shutil.copy2(gi, backup)
        new, n = re.subn(r"(\n(\s*)Game_LowViolence\s+csgo_lv[^\n]*\n)", r"\1" + METAMOD_LINE + "\n", text, count=1)
        if n != 1:
            raise RuntimeError("could not find 'Game_LowViolence csgo_lv' in gameinfo.gi; add the Metamod line manually")
        gi.write_text(new, encoding="utf-8")
        return "gameinfo.gi patched (backup saved as gameinfo.gi.phantom_backup)"

    def install_css(self) -> str:
        rel = json.loads(_get(CSS_RELEASES))
        key = "with-runtime-windows" if _is_win() else "with-runtime-linux"
        asset = next((a for a in rel.get("assets", []) if key in a["name"]), None)
        if asset is None:
            raise RuntimeError(f"no '{key}' asset in latest CounterStrikeSharp release {rel.get('tag_name')}")
        zipfile.ZipFile(io.BytesIO(_get(asset["browser_download_url"], timeout=600))).extractall(self.csgo)
        return f"CounterStrikeSharp {rel.get('tag_name')} installed"

    def install_plugin(self, build_dir: Path | None = None) -> str:
        """Copies the built plugin (and contracts/adapter if built)."""
        src_root = Path(self.cfg.root) / "server-plugin"
        css = self.csgo / "addons" / "counterstrikesharp"
        if not css.exists():
            raise RuntimeError("CounterStrikeSharp is not installed")
        built = Path(build_dir) if build_dir else src_root / "PhantomAI.Plugin" / "bin" / "Release"
        if not (built / "PhantomAI.dll").exists():
            raise RuntimeError("plugin not built: run `dotnet build server-plugin -c Release` (install.bat does it)")
        dst = css / "plugins" / "PhantomAI"
        dst.mkdir(parents=True, exist_ok=True)
        for f in built.glob("PhantomAI.*"):
            shutil.copy2(f, dst / f.name)
        contracts = src_root / "PhantomAI.Contracts" / "bin" / "Release" / "PhantomAI.Contracts.dll"
        shared = css / "shared" / "PhantomAI.Contracts"
        shared.mkdir(parents=True, exist_ok=True)
        shutil.copy2(contracts, shared / contracts.name)
        # Plugin config (CounterStrikeSharp reads configs/plugins/<Assembly>/<Assembly>.json):
        # keep the bridge address in sync with config/phantom.json, preserve other user edits.
        cfg_f = css / "configs" / "plugins" / "PhantomAI" / "PhantomAI.json"
        cfg_f.parent.mkdir(parents=True, exist_ok=True)
        pc = json.loads(cfg_f.read_text(encoding="utf-8")) if cfg_f.exists() else {}
        pc["BrainHost"], pc["BrainPort"] = self.cfg.bridge_host, int(self.cfg.bridge_port)
        cfg_f.write_text(json.dumps(pc, indent=2), encoding="utf-8")
        msg = f"plugin installed to {dst}"
        adapter = src_root / "PhantomAI.BotControllerAdapter" / "bin" / "Release" / "PhantomAI.BotControllerAdapter.dll"
        if adapter.exists():
            ad = css / "plugins" / "PhantomAI.BotControllerAdapter"
            ad.mkdir(parents=True, exist_ok=True)
            shutil.copy2(adapter, ad / adapter.name)
            msg += "; Bot-Controller adapter installed"
        return msg

    def install_all(self, skip_cs2: bool = False) -> list[str]:
        steps = []
        steps.append(self.install_steamcmd())
        if not skip_cs2:
            steps.append(self.install_cs2())
        steps.append(self.install_metamod())
        steps.append(self.patch_gameinfo())
        steps.append(self.install_css())
        steps.append(self.install_plugin())
        return steps

    # ------------------------------------------------------------ run/stop
    def start(self, map_name: str | None = None, extra: list[str] | None = None) -> dict:
        st = self.status()
        if st["running"]:
            return st
        if not st["installed"]:
            raise RuntimeError("server is not fully installed: run install.bat")
        exe = self.paths()["cs2_exe"]
        args = [exe, "-dedicated", "-console", "-usercon", "-port", str(self.cfg.server_port), "+sv_lan", "1",
                "+game_type", "0", "+game_mode", "1", "-maxplayers", "12", "+map", map_name or self.cfg.default_map,
                "+bot_quota", "0"] + (extra or [])
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        lf = open(self.log_file, "ab")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if _is_win() else 0
        self.proc = subprocess.Popen(args, cwd=str(Path(exe).parent), stdout=lf, stderr=subprocess.STDOUT, creationflags=flags)
        (Path(self.cfg.runtime_dir)).mkdir(parents=True, exist_ok=True)
        (Path(self.cfg.runtime_dir) / "cs2.pid").write_text(str(self.proc.pid))
        return self.status()

    def stop(self, timeout: float = 10.0) -> dict:
        pid_f = Path(self.cfg.runtime_dir) / "cs2.pid"
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        elif pid_f.exists():  # started by an earlier brain process
            pid = int(pid_f.read_text())
            try:
                import psutil

                p = psutil.Process(pid)
                if "cs2" in p.name().lower():
                    p.terminate()
                    p.wait(timeout)
            except Exception:
                pass
        pid_f.unlink(missing_ok=True)
        self.proc = None
        return self.status()

    def tail_log(self, n: int = 200) -> list[str]:
        if not self.log_file.exists():
            return []
        with open(self.log_file, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 64000))
            return f.read().decode("utf-8", errors="replace").splitlines()[-n:]


def main(argv=None) -> None:
    import argparse

    from ..util.config import load_config

    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser(prog="phantom.server.manager")
    ap.add_argument("cmd", choices=["install", "install-plugin", "update", "start", "stop", "status"])
    ap.add_argument("--skip-cs2", action="store_true")
    ap.add_argument("--map", default=None)
    a = ap.parse_args(argv)
    m = ServerManager(load_config())
    try:
        if a.cmd == "install":
            for s in m.install_all(skip_cs2=a.skip_cs2):
                print("[ok]", s)
        elif a.cmd == "install-plugin":
            print("[ok]", m.install_plugin())
        elif a.cmd == "update":
            print("[ok]", m.install_cs2())
            print("[ok]", m.install_plugin())
        elif a.cmd == "start":
            print(json.dumps(m.start(a.map), indent=1))
        elif a.cmd == "stop":
            print(json.dumps(m.stop(), indent=1))
        else:
            print(json.dumps(m.status(), indent=1))
    except Exception as e:
        print("[error]", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
