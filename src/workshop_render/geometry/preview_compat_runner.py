"""Child-only limits before replacing this process with the offline WASM decoder."""
import os
import sys

node, script, source, output, mode, codec = sys.argv[1:]
if sys.platform.startswith("linux"):
    import resource
    resource.setrlimit(resource.RLIMIT_CPU,(20,22))
    # Basis WASM reserves additional virtual address space. The measured
    # 2048² four-map transcode peaks below 240 MiB resident, and large
    # geometry-only stages below 190 MiB RSS. Keep Node heap, WASM, pixel
    # and cgroup allocations bounded. Virtual address limits are not RSS.
    as_limit=(2304 if codec == "basis" else 2560)*1024**2
    resource.setrlimit(resource.RLIMIT_AS,(as_limit,as_limit))
    resource.setrlimit(resource.RLIMIT_FSIZE,(32*1024**2,32*1024**2))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
# Windows is not the production deployment target; parent still imposes wall
# timeout and output cap, and the Node heap/WASM memory bounds apply.
os.execv(node,[node,"--disable-wasm-trap-handler","--max-old-space-size=192",
               "--wasm-max-mem-pages=4096",script,source,output,mode])
