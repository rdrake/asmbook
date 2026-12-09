import icicle as I
from session import Session
s=Session(); import sys; e=I.Icicle("armv7a", jit=sys.argv[1]=="1", jit_mem=sys.argv[1]=="1"); RWX=I.MemoryProtection.ExecuteReadWrite
e.mem_map(0x10000,0x10000,RWX); e.mem_map(0x80000,0x10000,I.MemoryProtection.ReadWrite)
(secs,start,end),_,_=s.assemble("mov r0, #1\n"); e.mem_write(*secs[".text"]); e.pc=start; e.run_until(end); print("r0",e.reg_read("r0"))
for how in ("write","unmap-remap","guest-store"):
    try:
        if how=="write": e.mem_write(start, bytes.fromhex("0200a0e3"))
        elif how=="unmap-remap":
            e.mem_unmap(start,0x1000); e.mem_map(start,0x1000,RWX); e.mem_write(start, bytes.fromhex("0300a0e3")+secs[".text"][1][4:])
        else:
            (s2,st2,en2),_,_=s.assemble(f"ldr r1, ={start:#x}\nldr r2, =0xe3a00004\nstr r2, [r1]\n"); e.mem_write(*s2[".text"]); e.pc=st2; r=e.run_until(en2); print("  store run",r,e.exception_code)
        e.pc=start; r=e.run_until(end); print(how,"->",e.reg_read("r0"),r,e.exception_code)
    except Exception as x: print(how,"EXC",x)
