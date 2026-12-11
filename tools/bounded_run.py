"""Bound one native Windows process tree; preserve exclusive, capped evidence.

The child is created suspended, assigned to a kill-on-close Job Object, and
only then resumed. Only three explicitly listed standard-I/O handles are
inherited. Parent-owned pipe draining enforces the *combined* stdout/stderr
file-byte cap without file-size polling overshoot. No command shell is used.
"""

from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
POLL_MS = 50
CLEANUP_MS = 5000
MAX_ACTIVE_PROCESSES = 64


class SecurityAttributes(c.Structure):
    _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", c.c_void_p), ("bInheritHandle", w.BOOL)]


class StartupInfo(c.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
        ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
        ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
        ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
        ("lpReserved2", c.c_void_p), ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE), ("hStdError", w.HANDLE),
    ]


class StartupInfoEx(c.Structure):
    _fields_ = [("StartupInfo", StartupInfo), ("lpAttributeList", c.c_void_p)]


class ProcessInformation(c.Structure):
    _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]


class BasicLimit(c.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c.c_longlong), ("PerJobUserTimeLimit", c.c_longlong),
        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", c.c_size_t), ("MaximumWorkingSetSize", c.c_size_t),
        ("ActiveProcessLimit", w.DWORD), ("Affinity", c.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD),
    ]


class IoCounters(c.Structure):
    _fields_ = [(name, c.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class ExtendedLimit(c.Structure):
    _fields_ = [("BasicLimitInformation", BasicLimit), ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", c.c_size_t), ("JobMemoryLimit", c.c_size_t),
                ("PeakProcessMemoryUsed", c.c_size_t), ("PeakJobMemoryUsed", c.c_size_t)]


class BasicAccounting(c.Structure):
    _fields_ = [("TotalUserTime", c.c_longlong), ("TotalKernelTime", c.c_longlong),
                ("ThisPeriodTotalUserTime", c.c_longlong), ("ThisPeriodTotalKernelTime", c.c_longlong),
                ("TotalPageFaultCount", w.DWORD), ("TotalProcesses", w.DWORD),
                ("ActiveProcesses", w.DWORD), ("TotalTerminatedProcesses", w.DWORD)]


class CompletionAssociation(c.Structure):
    _fields_ = [("CompletionKey", c.c_void_p), ("CompletionPort", w.HANDLE)]


def native_api():
    k = c.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CloseHandle": ([w.HANDLE], w.BOOL),
        "CreateJobObjectW": ([c.c_void_p, w.LPCWSTR], w.HANDLE),
        "SetInformationJobObject": ([w.HANDLE, c.c_int, c.c_void_p, w.DWORD], w.BOOL),
        "QueryInformationJobObject": ([w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p], w.BOOL),
        "AssignProcessToJobObject": ([w.HANDLE, w.HANDLE], w.BOOL),
        "TerminateJobObject": ([w.HANDLE, w.UINT], w.BOOL),
        "TerminateProcess": ([w.HANDLE, w.UINT], w.BOOL),
        "WaitForSingleObject": ([w.HANDLE, w.DWORD], w.DWORD),
        "GetExitCodeProcess": ([w.HANDLE, c.POINTER(w.DWORD)], w.BOOL),
        "ResumeThread": ([w.HANDLE], w.DWORD),
        "CreatePipe": ([c.POINTER(w.HANDLE), c.POINTER(w.HANDLE), c.POINTER(SecurityAttributes), w.DWORD], w.BOOL),
        "SetHandleInformation": ([w.HANDLE, w.DWORD, w.DWORD], w.BOOL),
        "PeekNamedPipe": ([w.HANDLE, c.c_void_p, w.DWORD, c.c_void_p, c.POINTER(w.DWORD), c.c_void_p], w.BOOL),
        "ReadFile": ([w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p], w.BOOL),
        "CreateFileW": ([w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(SecurityAttributes), w.DWORD, w.DWORD, w.HANDLE], w.HANDLE),
        "InitializeProcThreadAttributeList": ([c.c_void_p, w.DWORD, w.DWORD, c.POINTER(c.c_size_t)], w.BOOL),
        "UpdateProcThreadAttribute": ([c.c_void_p, w.DWORD, c.c_size_t, c.c_void_p, c.c_size_t, c.c_void_p, c.c_void_p], w.BOOL),
        "DeleteProcThreadAttributeList": ([c.c_void_p], None),
        "CreateProcessW": ([w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p, w.BOOL, w.DWORD,
                            c.c_void_p, w.LPCWSTR, c.c_void_p, c.POINTER(ProcessInformation)], w.BOOL),
        "CreateIoCompletionPort": ([w.HANDLE, w.HANDLE, c.c_size_t, w.DWORD], w.HANDLE),
        "GetQueuedCompletionStatus": ([w.HANDLE, c.POINTER(w.DWORD), c.POINTER(c.c_size_t), c.POINTER(c.c_void_p), w.DWORD], w.BOOL),
    }
    for name, (args, result) in signatures.items():
        fn = getattr(k, name)
        fn.argtypes = args
        fn.restype = result
    return k


def checked(ok, operation):
    if not ok:
        raise OSError(c.get_last_error(), f"{operation}: {c.WinError(c.get_last_error())}")
    return ok


def supervise(argv, prefix, timeout, memory_bytes, max_log_bytes, *, show_window=False):
    if type(show_window) is not bool:
        raise TypeError("show_window must be an explicit boolean")
    k = native_api()
    owned = []
    job = port = process = thread = attrs = None
    assigned = False
    started = time.monotonic()
    cleanup = {"job_closed": False, "direct_process_signaled": None, "active_job_processes_after_termination": None,
               "handles_closed": False, "boundary": "Windows Job Object; no breakaway permission; shared host is not a security sandbox."}
    result = {"schema_version": 1, "argv": argv, "cwd": str(PACKAGE_ROOT), "outcome": "STARTUP_FAILED",
              "exit_code": None, "timed_out": False, "log_limit": False, "resource_limit_messages": [],
              "timeout_seconds": timeout, "max_job_memory_bytes": memory_bytes,
              "active_process_limit": MAX_ACTIVE_PROCESSES, "max_combined_log_bytes": max_log_bytes,
              "show_window": show_window,
              "captured_stdout_bytes": 0, "captured_stderr_bytes": 0, "cleanup": cleanup}
    output_files = {}
    paths = {key: Path(str(prefix) + suffix) for key, suffix in
             (("stdout", ".stdout"), ("stderr", ".stderr"), ("result", ".result.json"))}
    # Reserve the result first. Colliding existing evidence is never replaced.
    result_file = paths["result"].open("xb", buffering=0)

    def own(handle):
        if handle in (None, 0, c.c_void_p(-1).value):
            raise c.WinError(c.get_last_error())
        owned.append(handle)
        return handle

    def close(handle):
        if handle is not None and handle in owned:
            checked(k.CloseHandle(handle), "CloseHandle")
            owned.remove(handle)

    def active_processes():
        info = BasicAccounting()
        checked(k.QueryInformationJobObject(job, 1, c.byref(info), c.sizeof(info), None), "QueryInformationJobObject(accounting)")
        return int(info.ActiveProcesses)

    def completion_messages(wait_ms=0):
        messages = []
        while True:
            message = w.DWORD()
            key = c.c_size_t()
            value = c.c_void_p()
            ok = k.GetQueuedCompletionStatus(port, c.byref(message), c.byref(key), c.byref(value), wait_ms)
            if not ok:
                if c.get_last_error() == 258:  # WAIT_TIMEOUT
                    break
                checked(ok, "GetQueuedCompletionStatus")
            messages.append(int(message.value))
            wait_ms = 0
        return messages

    pipes = {}
    def drain():
        # At most 128 KiB per iteration, so a noisy pipe cannot starve deadlines.
        overflow = False
        for name, read_handle in pipes.items():
            available = w.DWORD()
            if not k.PeekNamedPipe(read_handle, None, 0, None, c.byref(available), None):
                if c.get_last_error() == 109:  # ERROR_BROKEN_PIPE
                    continue
                checked(False, "PeekNamedPipe")
            if not available.value:
                continue
            total = result["captured_stdout_bytes"] + result["captured_stderr_bytes"]
            remaining = max_log_bytes - total
            if available.value > remaining:
                overflow = True
            count = min(int(available.value), remaining, 65536)
            if count:
                buffer = c.create_string_buffer(count)
                received = w.DWORD()
                checked(k.ReadFile(read_handle, buffer, count, c.byref(received), None), "ReadFile")
                output_files[name].write(buffer.raw[:received.value])
                result[f"captured_{name}_bytes"] += int(received.value)
        return overflow

    try:
        for name in ("stdout", "stderr"):
            output_files[name] = paths[name].open("xb", buffering=0)
        job = own(k.CreateJobObjectW(None, None))
        limits = ExtendedLimit()
        limits.BasicLimitInformation.LimitFlags = 0x2000 | 0x200 | 0x8  # kill-on-close, job memory, active processes
        limits.BasicLimitInformation.ActiveProcessLimit = MAX_ACTIVE_PROCESSES
        limits.JobMemoryLimit = memory_bytes
        checked(k.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)), "SetInformationJobObject(limits)")
        port = own(k.CreateIoCompletionPort(c.c_void_p(-1), None, 0, 1))
        association = CompletionAssociation(1, port)
        checked(k.SetInformationJobObject(job, 7, c.byref(association), c.sizeof(association)), "SetInformationJobObject(completion port)")
        security = SecurityAttributes(c.sizeof(SecurityAttributes), None, True)
        child_handles = []
        for name in ("stdout", "stderr"):
            rd, wr = w.HANDLE(), w.HANDLE()
            checked(k.CreatePipe(c.byref(rd), c.byref(wr), c.byref(security), 65536), "CreatePipe")
            own(rd.value)
            own(wr.value)
            checked(k.SetHandleInformation(rd.value, 1, 0), "SetHandleInformation")
            pipes[name] = rd.value
            child_handles.append(wr.value)
        stdin = own(k.CreateFileW("NUL", 0x80000000, 3, c.byref(security), 3, 0x80, None))
        inherited = (w.HANDLE * 3)(stdin, *child_handles)
        size = c.c_size_t()
        k.InitializeProcThreadAttributeList(None, 1, 0, c.byref(size))
        if c.get_last_error() != 122:
            raise c.WinError(c.get_last_error())
        storage = c.create_string_buffer(size.value)
        attribute_ptr = c.cast(storage, c.c_void_p)
        checked(k.InitializeProcThreadAttributeList(attribute_ptr, 1, 0, c.byref(size)), "InitializeProcThreadAttributeList")
        attrs = attribute_ptr  # Delete only an attribute list that initialized.
        checked(k.UpdateProcThreadAttribute(attrs, 0, 0x20002, c.byref(inherited), c.sizeof(inherited), None, None), "UpdateProcThreadAttribute(handle list)")
        startup = StartupInfoEx()
        startup.StartupInfo.cb = c.sizeof(startup)
        startup.StartupInfo.dwFlags = 0x100 | 1
        startup.StartupInfo.wShowWindow = 1 if show_window else 0
        startup.StartupInfo.hStdInput = stdin
        startup.StartupInfo.hStdOutput, startup.StartupInfo.hStdError = child_handles
        startup.lpAttributeList = attrs
        pi = ProcessInformation()
        command = c.create_unicode_buffer(subprocess.list2cmdline(argv))
        creation_flags = 0x4 | 0x80000 | (0 if show_window else 0x08000000)
        checked(k.CreateProcessW(argv[0], command, None, None, True, creation_flags,
                                 None, str(PACKAGE_ROOT), c.byref(startup), c.byref(pi)), "CreateProcessW")
        process, thread = own(pi.hProcess), own(pi.hThread)
        result["process_id"] = int(pi.dwProcessId)
        k.DeleteProcThreadAttributeList(attrs)
        attrs = None
        for handle in [stdin, *child_handles]:
            close(handle)
        checked(k.AssignProcessToJobObject(job, process), "AssignProcessToJobObject")
        assigned = True
        if k.ResumeThread(thread) == 0xFFFFFFFF:
            raise c.WinError(c.get_last_error())
        close(thread)
        thread = None
        deadline = started + timeout
        while True:
            if drain():
                result["outcome"], result["log_limit"] = "LOG_LIMIT", True
                break
            messages = completion_messages()
            limited = [m for m in messages if m in (3, 9, 10)]
            if limited:
                result["resource_limit_messages"].extend(limited)
                result["outcome"] = "RESOURCE_LIMIT"
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                result["outcome"], result["timed_out"] = "TIMEOUT", True
                break
            wait = k.WaitForSingleObject(process, min(POLL_MS, max(1, math.ceil(remaining * 1000))))
            if wait == 0:
                result["outcome"] = "PROCESS_EXITED"
                break
            if wait != 258:
                raise c.WinError(c.get_last_error())
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"[:8192]
        result["outcome"] = "SUPERVISOR_ERROR" if assigned else "STARTUP_FAILED"
    finally:
        errors = []
        try:
            if attrs:
                k.DeleteProcThreadAttributeList(attrs)
            if process is not None and not assigned:
                # Assignment failure leaves a suspended process outside the job.
                checked(k.TerminateProcess(process, 0xC000013A), "TerminateProcess(unassigned)")
            if job is not None:
                if active_processes():
                    checked(k.TerminateJobObject(job, 0xC000013A), "TerminateJobObject")
                cleanup_deadline = time.monotonic() + CLEANUP_MS / 1000
                while active_processes() and time.monotonic() < cleanup_deadline:
                    completion_messages(max(1, min(POLL_MS, int((cleanup_deadline - time.monotonic()) * 1000))))
                cleanup["active_job_processes_after_termination"] = active_processes()
                info = ExtendedLimit()
                if k.QueryInformationJobObject(job, 9, c.byref(info), c.sizeof(info), None):
                    result["peak_job_memory_bytes"] = int(info.PeakJobMemoryUsed)
            if process is not None:
                cleanup["direct_process_signaled"] = k.WaitForSingleObject(process, CLEANUP_MS) == 0
                exit_code = w.DWORD()
                checked(k.GetExitCodeProcess(process, c.byref(exit_code)), "GetExitCodeProcess")
                result["exit_code"] = int(exit_code.value)
            # Job writers have exited: preserve their remaining output up to cap.
            for _ in range(max_log_bytes // 65536 + 2):
                before = result["captured_stdout_bytes"] + result["captured_stderr_bytes"]
                if drain():
                    result["log_limit"] = True
                    if result["outcome"] == "PROCESS_EXITED":
                        result["outcome"] = "LOG_LIMIT"
                    break
                if before == result["captured_stdout_bytes"] + result["captured_stderr_bytes"]:
                    break
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            # Closing the job is the final kill boundary even after cleanup errors.
            for handle in [job, *list(reversed(owned))]:
                try:
                    close(handle)
                    if handle is not None and handle == job:
                        cleanup["job_closed"] = True
                except Exception as exc:
                    errors.append(str(exc))
            cleanup["handles_closed"] = not owned
            for file in output_files.values():
                file.close()
        if errors or cleanup["active_job_processes_after_termination"] not in (None, 0) or cleanup["direct_process_signaled"] is False:
            cleanup["errors"] = errors
            result["outcome"] = "CLEANUP_FAILED"
        elif result["outcome"] == "PROCESS_EXITED":
            result["outcome"] = "SUCCESS" if result["exit_code"] == 0 else "EXIT_NONZERO"
        result["elapsed_seconds"] = round(time.monotonic() - started, 6)
        result_file.write((json.dumps(result, indent=2, allow_nan=False) + "\n").encode("utf-8"))
        result_file.close()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-prefix", required=True)
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--memory-mib", type=int, default=4096)
    parser.add_argument("--max-log-bytes", type=int, default=16 * 1024 * 1024)
    parser.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This supervisor requires native Windows.")
    prefix = Path(args.output_prefix)
    if not prefix.is_absolute() or not prefix.parent.is_dir():
        parser.error("Output prefix must be absolute with an existing parent directory.")
    if not prefix.parent.resolve().is_relative_to(PACKAGE_ROOT):
        parser.error("Output parent must remain inside this prototype package.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", prefix.name):
        parser.error("Output prefix basename contains unsupported characters.")
    if not math.isfinite(args.timeout) or not 0.1 <= args.timeout <= 3600:
        parser.error("Timeout must be finite and between 0.1 and 3600 seconds.")
    if not 16 <= args.memory_mib <= 8192 or not 1024 <= args.max_log_bytes <= 64 * 1024 * 1024:
        parser.error("Memory must be 16..8192 MiB; combined logs must be 1024..67108864 bytes.")
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not argv or len(argv) > 128 or any("\x00" in a for a in argv):
        parser.error("A native executable and at most 128 NUL-free arguments are required.")
    if sum(len(a.encode("utf-8")) for a in argv) > 32000 or len(subprocess.list2cmdline(argv)) > 32766:
        parser.error("Command exceeds bounded Windows argument limits.")
    executable = Path(argv[0])
    if not executable.is_absolute() or not executable.is_file() or executable.suffix.lower() != ".exe":
        parser.error("The executable must be an absolute existing .exe file.")
    for suffix in (".stdout", ".stderr", ".result.json"):
        if Path(str(prefix) + suffix).exists():
            parser.error("Evidence paths must not already exist.")
    try:
        result = supervise(argv, prefix, args.timeout, args.memory_mib * 1024 * 1024, args.max_log_bytes)
    except Exception as exc:
        print(f"Supervisor startup/evidence failure: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"outcome": result["outcome"], "exit_code": result["exit_code"], "result": str(prefix) + ".result.json"}))
    return 0 if result["outcome"] == "SUCCESS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
