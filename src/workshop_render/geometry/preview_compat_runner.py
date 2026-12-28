"""Child-only limits before replacing this process with the offline WASM decoder."""
import os
import sys

if sys.platform.startswith("linux"):
    import resource
    resource.setrlimit(resource.RLIMIT_CPU,(20,22))
    resource.setrlimit(resource.RLIMIT_AS,(1536*1024**2,1536*1024**2))
    resource.setrlimit(resource.RLIMIT_FSIZE,(32*1024**2,32*1024**2))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
# Windows is not the production deployment target; parent still imposes wall
# timeout and output cap, and the Node heap/WASM memory bounds apply.
node, script, source, output = sys.argv[1:]
os.execv(node,[node,"--disable-wasm-trap-handler","--max-old-space-size=192",
               "--wasm-max-mem-pages=4096",script,source,output])
