# URDF dependency bundles

See the [worked URDF XML example](urdf-worked-example.md) for visual versus
collision, reference paths, joint transforms, and the renderer boundary.

One self-contained expanded URDF can be uploaded directly. Include its URDF and
all relative dependencies in one ZIP or 7z archive when it references meshes.
Keep the original relative paths, including the package directory for ROS
package URIs. Expand Xacro first. Archive formats are not converted into editable
parts or mating constraints; existing URDF links and joints remain intact.

The upload limit is 32 MiB, archive contents are limited to 64 MiB expanded,
each member is at most 32 MiB, and one URDF is limited to 2 MiB. The 7z reader
accepts at most 256 paths. Encrypted or split outer archives, symbolic links
and unsafe or ambiguous paths are not accepted. Unreferenced auxiliary files
of any extension (including scripts, metadata and nested archive bytes) are
opaque bounded members, retained in the original private source archive.
They are never executed, fetched, extracted to disk or recursively unpacked.
Only actual URDF references use the supported mesh decoders. A referenced
unsupported mesh still receives an actionable import error. 7z never extracts
to disk. An ordinary unencrypted 7z archive is
recommended; if a particular method, metadata or limit prevents import, repackage
the same dependencies as ZIP rather than renaming the file.

Install the pinned py7zr dependency using the worker requirements or pip install .
when rebuilding the renderer deployment. The API itself does not need py7zr.
The worker launches a private 7z subprocess with a six-second wall deadline and a
384 MiB OS process memory limit (Linux resource limit or Windows Job Object). If
the process limit cannot be applied, 7z is rejected instead of decoding without
limits. Account for this child and one up-to-64-MiB in-memory cache entry in the
renderer container memory budget; existing worker concurrency limits still apply.
The original input archive is preserved only in private object storage; clients
receive no source file or model geometry from preview routes.
