import glob, os, sys, subprocess, time

patch_file_path = "/cowrie/cowrie-git/var/custom_python/sitecustomize.py"
print("[COWRIE-START] Waiting for sitecustomize.py to be created by ips-engine...", flush=True)
while not os.path.exists(patch_file_path):
    time.sleep(0.5)
time.sleep(2.0)
print("[COWRIE-START] patch file found. Proceeding with virtualenv hook injection...", flush=True)

site_packages = glob.glob("/cowrie/cowrie-env/lib/python*/site-packages")
if site_packages:
    try:
        pth_file = os.path.join(site_packages[0], "z_cowrie_patch.pth")
        with open(pth_file, "w") as f:
            f.write("import sys; sys.path.insert(0, '/cowrie/cowrie-git/var/custom_python'); import sitecustomize\n")
        print("[COWRIE-PATCH] Successfully injected patch into virtualenv.", flush=True)
    except Exception as e:
        print(f"[COWRIE-PATCH-ERROR] Failed to write pth file: {e}", flush=True)
else:
    print("[COWRIE-PATCH-ERROR] Could not find site-packages directory.", flush=True)

cmd = [
    "/cowrie/cowrie-env/bin/python",
    "-c",
    "import sys; from twisted.scripts.twistd import run; sys.argv = ['twistd', '--umask=0022', '--pidfile=', '-n', '-l', '-', 'cowrie']; run()"
]

print("[COWRIE-START] Spawning twistd...", flush=True)
proc = subprocess.Popen(cmd, stdout=sys.stdout, stderr=sys.stderr)

time.sleep(3)
if proc.poll() is not None:
    print(f"[COWRIE-FATAL] twistd exited immediately with code {proc.returncode}!", flush=True)
    log_path = "/cowrie/cowrie-git/var/log/cowrie/cowrie.log"
    if os.path.exists(log_path):
        print(f"[COWRIE-FATAL] Printing last 50 lines of {log_path}:", flush=True)
        with open(log_path, "r") as f:
            lines = f.readlines()
            for line in lines[-50:]:
                print(line.strip(), flush=True)
    sys.exit(proc.returncode)
else:
    print("[COWRIE-START] twistd has started successfully. Active and monitoring.", flush=True)
    exit_code = proc.wait()
    sys.exit(exit_code)
