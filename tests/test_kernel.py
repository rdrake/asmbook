"""Drive the real kernel through jupyter_client."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from conftest import Kernel

PROGRAM = """\
.data
msg: .asciz "hi\\n"
nums: .word 10, -10, 100
.text
mov w0, #10
ldr x1, =nums
ldr w2, [x1, #4]
bl helper
b done
helper: add w3, w0, w2
ret
done:
%regs w0-w3 signed
"""


def test_no_debugger_is_advertised(kernel: Kernel) -> None:
    msg_id = kernel.client.kernel_info()
    features = kernel.reply_to(msg_id)["content"].get("supported_features", [])
    assert "debugger" not in features


def test_language_info(kernel: Kernel) -> None:
    msg_id = kernel.client.kernel_info()
    info = kernel.reply_to(msg_id)["content"]["language_info"]
    assert info["mimetype"] == "text/x-armasm"
    assert info["file_extension"] == ".s"


def test_program_from_the_brief(fresh: Kernel) -> None:
    reply = fresh.run(PROGRAM)
    assert reply.ok, reply.message
    shown = reply.displays[0]
    assert "w0 = 10" in shown
    assert "w2 = -10" in shown
    assert "w3 = 0" in shown


def test_changed_registers_are_marked(fresh: Kernel) -> None:
    reply = fresh.run("mov x1, #5\n%regs x0-x1")
    assert reply.ok, reply.message
    lines = reply.displays[0]
    assert "*x1 = 5" in lines
    assert "*x0" not in lines


def test_state_labels_and_subroutines_persist(fresh: Kernel) -> None:
    assert fresh.run("%%define\n.data\ntbl: .quad 5, 6, 7\n.text\ntwice: add x0, x0, x0\nret").ok
    reply = fresh.run(
        "mov x0, #21\nbl twice\nldr x1, =tbl\nldr x2, [x1, #16]\n%assert x0 == 42\n%assert x2 == 7"
    )
    assert reply.ok, reply.message


def test_define_does_not_run(fresh: Kernel) -> None:
    assert fresh.run("mov x0, #1").ok
    assert fresh.run("%%define\nf: mov x0, #99\nret").ok
    assert fresh.run("%assert x0 == 1").ok


def test_registers_persist_across_cells(fresh: Kernel) -> None:
    assert fresh.run("mov x5, #7").ok
    assert fresh.run("add x5, x5, #1\n%assert x5 == 8").ok


def test_reset_gives_a_clean_machine(fresh: Kernel) -> None:
    assert fresh.run("mov x3, #3\nlbl: nop").ok
    reply = fresh.run("%reset\n%assert x3 == 0")
    assert reply.ok, reply.message
    assert not fresh.run("b lbl").ok


def test_write_and_exit_system_calls(fresh: Kernel) -> None:
    reply = fresh.run(
        '.data\nm: .ascii "hello\\n"\ne: .ascii "oops\\n"\n.text\n'
        "mov x0, #1\nldr x1, =m\nmov x2, #6\nmov x8, #64\nsvc #0\n"
        "mov x0, #2\nldr x1, =e\nmov x2, #5\nsvc #0\n"
        "mov x0, #0\nmov x8, #93\nsvc #0\nmov x9, #1\n%assert x9 == 0"
    )
    assert reply.ok, reply.message
    assert reply.stdout == "hello\n"
    assert reply.stderr == "oops\n"


def test_assembler_errors_fail_the_cell_with_lines(fresh: Kernel) -> None:
    reply = fresh.run("mov w0, #1\nfoo x1\nadd w0, w1, x2\n")
    assert not reply.ok
    assert reply.content["ename"] == "AssemblyError"
    assert "line 2" in reply.message
    assert "foo x1" in reply.message
    assert "line 3" in reply.message
    assert reply.errors, "an error message must be published"


def test_undefined_label_names_the_line(fresh: Kernel) -> None:
    reply = fresh.run("nop\nldr x0, =nosuch\n")
    assert not reply.ok
    assert "undefined label 'nosuch'" in reply.message
    assert "line 2" in reply.message


def test_fault_names_instruction_and_address(fresh: Kernel) -> None:
    reply = fresh.run("mov x9, #0x1234\nldr x1, [x9]\n")
    assert reply.content["ename"] == "Fault"
    assert "0x1234" in reply.message
    assert "line 2" in reply.message
    assert "ldr x1, [x9]" in reply.message


def test_endless_loop_hits_the_time_limit(fresh: Kernel) -> None:
    start = time.monotonic()
    reply = fresh.run("%timeout 1\nloop: b loop\n")
    assert reply.content["ename"] == "TimeLimit"
    assert "endless loop?" in reply.message
    assert time.monotonic() - start < 10
    assert fresh.run("%timeout 5").ok


def test_output_before_a_failure_is_kept(fresh: Kernel) -> None:
    reply = fresh.run(
        '.data\nm: .ascii "before\\n"\n.text\n'
        "mov x0, #1\nldr x1, =m\nmov x2, #7\nmov x8, #64\nsvc #0\nmov x8, #99\nsvc #0\n"
    )
    assert reply.stdout == "before\n"
    assert reply.content["ename"] == "SystemCallError"


def test_svc_loop_still_times_out(fresh: Kernel) -> None:
    reply = fresh.run(
        '%timeout 1\n.data\nm: .ascii "x"\n.text\n'
        "l: mov x0, #1\nldr x1, =m\nmov x2, #0\nmov x8, #64\nsvc #0\nb l\n"
    )
    assert reply.content["ename"] == "TimeLimit"
    assert fresh.run("%timeout 5").ok


def test_failed_assert_fails_the_cell(fresh: Kernel) -> None:
    reply = fresh.run("mov x0, #41\n%assert x0 == 42")
    assert reply.content["ename"] == "AssertionError"
    assert "x0 = 41" in reply.message


def test_assert_signed_and_flags(fresh: Kernel) -> None:
    reply = fresh.run("mov x0, #-5\ncmp x0, #0\n%assert signed(x0) == -5 and n == 1 and z == 0")
    assert reply.ok, reply.message


def test_views(fresh: Kernel) -> None:
    reply = fresh.run(
        ".data\nv: .word 1, 2, 3\n.text\nmov x0, #7\nstr x0, [sp, #-16]!\n"
        "%flags\n%mem v 3\n%mem v 3 w hex\n%stack dec"
    )
    assert reply.ok, reply.message
    flags, mem, mem_hex, stack = reply.displays
    assert "N=0" in flags
    assert mem.endswith("1  2  3")
    assert "0x00000003" in mem_hex
    assert "7  <- sp" in stack


def test_unknown_magic_fails(fresh: Kernel) -> None:
    reply = fresh.run("%show registers")
    assert not reply.ok
    assert "unknown magic" in reply.message


def test_silent_execution_still_runs(fresh: Kernel) -> None:
    reply = fresh.run("mov x6, #66\n%regs x6", silent=True)
    assert reply.ok
    assert not reply.displays
    assert fresh.run("%assert x6 == 66").ok


def test_interrupt_fails_the_cell_and_keeps_state(fresh: Kernel) -> None:
    assert fresh.run("mov x4, #4").ok
    msg_id = fresh.client.execute("%timeout 60\nloop: b loop\n")
    time.sleep(1.0)
    fresh.manager.interrupt_kernel()
    reply = fresh.reply_to(msg_id, timeout=30)
    assert reply["content"]["ename"] == "Interrupted"
    assert fresh.run("%timeout 5\n%assert x4 == 4").ok


def test_comment_only_cell_runs_nothing(fresh: Kernel) -> None:
    reply = fresh.run("/* Code here */\n// nothing yet")
    assert reply.ok, reply.message


def test_assert_rejects_huge_values(fresh: Kernel) -> None:
    for expression in ("1 << 100000", "(1 << 200) * (1 << 200)", "x0 // 0"):
        reply = fresh.run(f"%assert {expression}")
        assert not reply.ok
        assert reply.content["ename"] == "CheckError"


def test_run_time_checks_fail_the_cell_and_can_be_turned_off(fresh: Kernel) -> None:
    assert fresh.run("%%define\nclobber: add x19, x19, #1\nret").ok
    reply = fresh.run("bl clobber")
    assert reply.content["ename"] == "CallingConventionError"
    assert "clobber (cell [" in reply.content["evalue"]
    assert fresh.run("%check off callee").ok
    assert fresh.run("bl clobber").ok
    listing = fresh.run("%check")
    assert "off  callee" in listing.stdout
    assert "on   sp" in listing.stdout
    assert fresh.run("%check on").ok
    assert fresh.run("bl clobber").content["ename"] == "CallingConventionError"


def test_check_magic_usage(fresh: Kernel) -> None:
    reply = fresh.run("%check off nosuch")
    assert reply.content["ename"] == "MagicError"
    assert "names: sp, callee, lr" in reply.content["evalue"]


def test_trace_cell_shows_a_table(fresh: Kernel) -> None:
    reply = fresh.run("%%trace\nmov x0, #5\ncmp x0, #5")
    assert reply.ok, reply.message
    table = reply.displays[0]
    assert "x0: 0 → 5" in table
    assert "nzcv: 0000 → 0110" in table


def test_trace_is_shown_before_the_error(fresh: Kernel) -> None:
    reply = fresh.run("%%trace 5 hex\nmov x1, #8\nldr x0, [x1]")
    assert reply.content["ename"] == "Fault"
    assert "x1: 0x0 → 0x8" in reply.displays[0]
    assert fresh.run("%%trace lots\nnop").content["ename"] == "ViewError"
