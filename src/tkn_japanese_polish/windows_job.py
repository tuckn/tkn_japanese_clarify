"""Start one Windows process tree per attempt, including any launcher shims."""

import ctypes
from contextlib import contextmanager
from ctypes import wintypes

CREATE_SUSPENDED = 0x00000004
TH32CS_SNAPTHREAD = 0x00000004
THREAD_SUSPEND_RESUME = 0x0002
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value


class ThreadEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", wintypes.LONG),
        ("tpDeltaPri", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
    ]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)


def api(name, result, *args):
    function = getattr(kernel, name)
    function.restype = result
    function.argtypes = args
    return function


HANDLE, DWORD, BOOL = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
create_job = api("CreateJobObjectW", HANDLE, ctypes.c_void_p, wintypes.LPCWSTR)
assign = api("AssignProcessToJobObject", BOOL, HANDLE, HANDLE)
terminate = api("TerminateJobObject", BOOL, HANDLE, wintypes.UINT)
open_process = api("OpenProcess", HANDLE, DWORD, BOOL, DWORD)
snapshot = api("CreateToolhelp32Snapshot", HANDLE, DWORD, DWORD)
first = api("Thread32First", BOOL, HANDLE, ctypes.POINTER(ThreadEntry))
next_thread = api("Thread32Next", BOOL, HANDLE, ctypes.POINTER(ThreadEntry))
open_thread = api("OpenThread", HANDLE, DWORD, BOOL, DWORD)
resume = api("ResumeThread", DWORD, HANDLE)
close = api("CloseHandle", BOOL, HANDLE)


@contextmanager
def handle(value):
    if not value or value == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield value
    finally:
        close(value)


def resume_primary_thread(pid):
    # Popen closes the primary thread handle. Before user code runs, the
    # newly created, suspended process has its initial thread to resume.
    with handle(snapshot(TH32CS_SNAPTHREAD, 0)) as threads:
        entry = ThreadEntry(dwSize=ctypes.sizeof(ThreadEntry))
        found = first(threads, ctypes.byref(entry))
        while found:
            if entry.th32OwnerProcessID == pid:
                with handle(
                    open_thread(THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                ) as thread:
                    if resume(thread) == 0xFFFFFFFF:
                        raise ctypes.WinError(ctypes.get_last_error())
                    return
            found = next_thread(threads, ctypes.byref(entry))
        raise OSError(f"起動したプロセスのスレッドが見つかりません: {pid}")


@contextmanager
def start(process):
    # Assign before resuming so even a fast launcher cannot spawn an untracked child.
    with handle(create_job(None, None)) as job:
        with handle(
            open_process(PROCESS_TERMINATE | PROCESS_SET_QUOTA, False, process.pid)
        ) as proc:
            if not assign(job, proc):
                raise ctypes.WinError(ctypes.get_last_error())
        resume_primary_thread(process.pid)

        def stop():
            if not terminate(job, 1):
                raise ctypes.WinError(ctypes.get_last_error())

        yield stop
