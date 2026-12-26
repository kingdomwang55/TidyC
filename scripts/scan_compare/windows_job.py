"""Windows x64 Job Object accounting. No background sampling or dependencies."""
import ctypes as ct
import os
from contextlib import contextmanager

# Windows SDK JOBOBJECT_BASIC_AND_IO_ACCOUNTING_INFORMATION and
# JOBOBJECT_EXTENDED_LIMIT_INFORMATION. DWORD is 32-bit even on x64.
DWORD, U64, HANDLE = ct.c_uint32, ct.c_uint64, ct.c_void_p
BASIC, BASIC_AND_IO, EXTENDED_LIMIT = 1, 8, 9
KILL_ON_CLOSE = 0x2000


class IO(ct.Structure):
    _fields_ = [(key, U64) for key in ("reads", "writes", "other", "read", "written", "other_bytes")]


class Accounting(ct.Structure):
    _fields_ = [
        ("user", U64), ("kernel", U64), ("period", U64 * 2),
        ("faults", DWORD), ("processes", DWORD), ("active", DWORD), ("terminated", DWORD),
        ("io", IO),
    ]


class Limits(ct.Structure):
    _fields_ = [
        ("time_limits", U64 * 2), ("flags", DWORD), ("working_sets", U64 * 2),
        ("active_limit", DWORD), ("affinity", U64), ("priority", DWORD), ("scheduling", DWORD),
        ("io", IO), ("memory_limits", U64 * 2), ("peak_process", U64), ("peak_job", U64),
    ]


if os.name == "nt":
    win = ct.WinDLL("kernel32", use_last_error=True)
    win.CreateJobObjectW.argtypes = (ct.c_void_p, ct.c_wchar_p)
    win.CreateJobObjectW.restype = HANDLE
    win.OpenProcess.argtypes = (DWORD, ct.c_int, DWORD)
    win.OpenProcess.restype = HANDLE
    win.AssignProcessToJobObject.argtypes = (HANDLE, HANDLE)
    win.SetInformationJobObject.argtypes = (HANDLE, DWORD, ct.c_void_p, DWORD)
    win.QueryInformationJobObject.argtypes = (HANDLE, DWORD, ct.c_void_p, DWORD, ct.c_void_p)
    win.CloseHandle.argtypes = (HANDLE,)


@contextmanager
def track(pid):
    """The controller owns the job. Closing it also stops any lingering scanner."""
    if os.name != "nt" or ct.sizeof(HANDLE) != 8:
        yield False
        return
    job = win.CreateJobObjectW(None, None)
    if not job:
        yield False
        return
    try:
        limits = Limits()
        limits.flags = KILL_ON_CLOSE
        attached = False
        if win.SetInformationJobObject(job, EXTENDED_LIMIT, ct.byref(limits), ct.sizeof(limits)):
            process = win.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
            if process:
                try:
                    attached = bool(win.AssignProcessToJobObject(job, process))
                finally:
                    win.CloseHandle(process)
        yield attached
    finally:
        win.CloseHandle(job)


def counters():
    # NULL resolves to the caller's innermost job. Only query after attachment.
    account, limits = Accounting(), Limits()
    query = win.QueryInformationJobObject
    has_io = query(None, BASIC_AND_IO, ct.byref(account), ct.sizeof(account), None)
    if not has_io and not query(None, BASIC, ct.byref(account), Accounting.io.offset, None):
        return None
    has_peak = query(None, EXTENDED_LIMIT, ct.byref(limits), ct.sizeof(limits), None)
    return (account.processes, account.user + account.kernel,
            account.io.read if has_io else None, account.io.written if has_io else None,
            limits.peak_job if has_peak else None)


def usage(before, after):
    if not before or not after or after[0] <= before[0]:
        return None  # don't pass off Python-only numbers as the whole process tree

    def delta(index, scale):
        if before[index] is None or after[index] is None or after[index] < before[index]:
            return None
        return (after[index] - before[index]) / scale

    return dict(cpu_ms=delta(1, 10000) or None, read_mib=delta(2, 2**20),
                write_mib=delta(3, 2**20), peak_mib=after[4] / 2**20 if after[4] else None)
