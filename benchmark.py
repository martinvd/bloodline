#!/usr/bin/env python3
"""Time bloodline and other line counters on the same source files.

    ./benchmark.py                          time bloodline and every counter below that is installed
    ./benchmark.py --command "old=./old"    also time another program

Every counter gets the same folder, with only the source files of one language, taken from fixed
versions of public repositories. Ignore files and other filters are off, so all of them count every
file. The "Files" and "Lines" columns show what each one counted.

"memory" runs find every file in the file cache. "disk" runs drop the file contents from the cache
first, which needs no administrator rights; folder listings stay cached.

This script runs on macOS and Linux. It needs Python 3.8, git and blood.
"""
import argparse, ctypes, json, mmap, os, platform, random, re, shlex, shutil, statistics, subprocess, sys, time
from pathlib import Path

REPOS = {
    "ripgrep": ("https://github.com/BurntSushi/ripgrep", "16.0.0", "669cb4c755db20b26c3af3d923c042ae224c7496", [".rs"]),
    "react": ("https://github.com/facebook/react", "v19.3.1", "61aa00df822d0eb76d0362eb8b6fdd3527693efe", [".js"]),
    "kubernetes": ("https://github.com/kubernetes/kubernetes", "v1.38.0", "bc998a1c03da86cbfa27d4904077a94ac827033f", [".go"]),
}
FOLDER = "{folder}"
COUNTERS = {
    "codestats": ["cs", "--no-gitignore", "--hidden", "--include-generated", "--no-gitattributes", "--no-config",
                  "--output", "json-compact"],
    "mezura": ["mezura", FOLDER, "--no-gitignore", "--no-ignore-files", "--search-in-dotted", "--no-local", "--no-default-config",
               "--hide", "keywords,tests", "--count-minified", "--count-generated", "--count-not-code",
               "--counting", "region", "--no-shebang", "--output", "json"],
    "scc": ["scc", "--no-gitignore", "--no-ignore", "--no-scc-ignore", "--no-complexity", "--no-cocomo", "--no-config"],
    "tokei": ["tokei", "--no-ignore", "--hidden"],
}
HERE = Path(__file__).resolve().parent
MAC = sys.platform == "darwin"
MB = 1024 * 1024
RUNS = 10


def output(*command):
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


def checkout(name, cache):
    url, tag, commit, _ = REPOS[name]
    path = cache / f"{name}-{tag}"
    if not (path / ".git").exists():
        print(f"downloading {name} {tag} to {path}", file=sys.stderr)
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", path], check=True)
    if output("git", "-C", str(path), "rev-parse", "HEAD") != commit:
        subprocess.run(["git", "-C", path, "fetch", "-q", "--depth", "1", url, commit], check=True)
        subprocess.run(["git", "-C", path, "checkout", "-q", "--detach", commit], check=True)
    return path


def source_folder(name, cache):
    """A copy of the repository with only the files of one language, which every counter knows."""
    repo, endings = checkout(name, cache), tuple(REPOS[name][3])
    folder = cache / f"{repo.name}-sources"
    if not folder.exists():
        unfinished = cache / f"{repo.name}-unfinished"
        shutil.rmtree(unfinished, ignore_errors=True)
        for path in files_below(repo):
            if path.endswith(endings):
                target = unfinished / os.path.relpath(path, repo)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        unfinished.rename(folder)
    return folder


def installed_counters():
    found = {}
    for name, command in COUNTERS.items():
        version = output(command[0], "--version") if shutil.which(command[0]) else ""
        number = re.search(r"\d+\.\d+(\.\d+)?", version)
        if number and (name != "codestats" or "codestats" in version):
            found[f"{name} {number.group()}"] = command
    return found


def counted(command, folder):
    """How many files and lines a counter reports."""
    report = output(*with_folder(command, folder))
    try:
        data = json.loads(report)
        total = data.get("total") or data["totals"]
        lines = total["lines"]
        return total.get("files", total.get("file_count")), lines["total"] if isinstance(lines, dict) else lines
    except (ValueError, KeyError, AttributeError, TypeError):
        rows = re.findall(r"^\s*Total\s+([\d,]+)\s+([\d,]+)", report, re.M)
        return tuple(int(n.replace(",", "")) for n in rows[-1]) if rows else ("?", "?")


def build(cache):
    binary = cache / "bloodline"
    try:
        subprocess.run(["blood", "build", "-o", binary], cwd=HERE, check=True, stdout=subprocess.DEVNULL)
    except FileNotFoundError:
        sys.exit("blood is not installed, see https://github.com/anomalyco/blood")
    return binary


def files_below(root):
    for folder, folders, names in os.walk(root):
        if ".git" in folders:
            folders.remove(".git")
        for name in names:
            path = os.path.join(folder, name)
            if not os.path.islink(path):
                yield path


def libc_with_mmap():
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mmap.restype = ctypes.c_void_p
    libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int64]
    libc.msync.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    return libc


def drop_from_cache(files, libc):
    MS_INVALIDATE = 2
    for path in files:
        fd = os.open(path, os.O_RDONLY)
        size = os.fstat(fd).st_size
        if size and MAC:
            address = libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_SHARED, fd, 0)
            failed = libc.msync(address, size, MS_INVALIDATE)
            libc.munmap(address, size)
            if failed:
                sys.exit(f"cannot drop {path} from the file cache")
        elif size:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        os.close(fd)


def mac_disk_bytes():
    drives = output("ioreg", "-c", "IOBlockStorageDriver", "-r", "-w0")
    return sum(int(n) for n in re.findall(r'"Bytes \(Read\)"=(\d+)', drives))


def with_folder(command, folder):
    if FOLDER in command:
        return [str(folder) if part == FOLDER else part for part in command]
    return [*command, str(folder)]


def run(command, folder):
    command = with_folder(command, folder)
    before = mac_disk_bytes() if MAC else 0
    discard = [(os.POSIX_SPAWN_OPEN, 1, os.devnull, os.O_WRONLY, 0)]
    start = time.perf_counter()
    pid = os.posix_spawnp(command[0], command, os.environ, file_actions=discard)
    _, status, usage = os.wait4(pid, 0)
    ms = (time.perf_counter() - start) * 1000
    if status:
        sys.exit(f"failed: {shlex.join(command)}")
    read = mac_disk_bytes() - before if MAC else usage.ru_inblock * 512
    return ms, read


def measure(commands, folder, from_disk, libc):
    files = list(files_below(folder)) if from_disk else []
    runs = {name: [] for name in commands}
    if not from_disk:
        for command in commands.values():
            run(command, folder)
    for _ in range(RUNS):
        for name in random.sample(list(commands), len(commands)):
            drop_from_cache(files, libc)
            runs[name].append(run(commands[name], folder))
    return runs


def shown(ms):
    return f"{ms:.1f}" if ms < 100 else f"{ms:.0f}"


def machine():
    if MAC:
        cpu, memory = output("sysctl", "-n", "machdep.cpu.brand_string"), int(output("sysctl", "-n", "hw.memsize"))
    else:
        found = re.search(r"model name\s*: (.*)", Path("/proc/cpuinfo").read_text())
        cpu = found.group(1) if found else platform.machine()
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return f"{cpu}, {os.cpu_count()} cores, {memory / 1024**3:.0f} GB memory, {platform.platform()}"


def warnings():
    if os.getloadavg()[0] > os.cpu_count() / 2:
        yield "other programs are using the processor"
    if MAC and "Battery Power" in output("pmset", "-g", "batt"):
        yield "the computer runs on battery"


def named_command(text):
    name, _, command = text.partition("=")
    if not command:
        raise argparse.ArgumentTypeError("use NAME=COMMAND")
    return name, shlex.split(command)


def main():
    if sys.platform not in ("darwin", "linux"):
        sys.exit("this benchmark runs on macOS and Linux only")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--command", action="append", default=[], type=named_command, metavar="NAME=COMMAND",
                        help="another program to time; the folder goes at the end, or where it says {folder}")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "bloodline-benchmark",
                        help="where to keep the repositories, default: %(default)s")
    options = parser.parse_args()
    cache = options.cache.expanduser().resolve()
    cache.mkdir(parents=True, exist_ok=True)
    commands = {"bloodline": [str(build(cache)), "--no-ignore", "--hidden"], **installed_counters(), **dict(options.command)}
    folders = {name: source_folder(name, cache) for name in REPOS}
    libc = libc_with_mmap() if MAC else None

    print(f"{machine()}\n")
    for warning in warnings():
        print(f"Warning: {warning}, so timings may be off.\n")
    print(f"| Repository | Files from | Counter | Median ms | All {RUNS} runs, ms | Files | Lines |")
    print("|---|---|---|---:|---|---:|---:|")
    for name, folder in folders.items():
        title = f"{name} {REPOS[name][1]} {' '.join(REPOS[name][3])}"
        size = sum(os.path.getsize(path) for path in files_below(folder))
        counts = {counter: counted(command, folder) for counter, command in commands.items()}
        for source in ("memory", "disk"):
            runs = measure(commands, folder, source == "disk", libc)
            read = statistics.median(disk for each in runs.values() for _, disk in each)
            if source == "memory" and read > size / 100:
                print(f"| {title} | memory | | | not enough free memory: {read / size:.0%} came from disk | | |", flush=True)
                continue
            for counter in sorted(runs, key=lambda c: statistics.median(ms for ms, _ in runs[c])):
                times = [ms for ms, _ in runs[counter]]
                print(f"| {title} | {source} | {counter} | {shown(statistics.median(times))} "
                      f"| {' '.join(map(shown, times))} | {counts[counter][0]} | {counts[counter][1]} |", flush=True)


if __name__ == "__main__":
    main()
