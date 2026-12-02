///|
extern "js" fn resolve_input(base : String, path : String) -> String =
  #| (base, path) => process.getBuiltinModule('path').resolve(base, path)

///|
fn search_sources(
  set : @par.RecoverySet,
  base : String,
  roots : Array[String],
  statuses : Array[@par.FileStatus],
) -> (Map[String, String], Array[(String, UInt64)]) raise {
  if roots.is_empty() {
    return (Map([]), [])
  }
  let wanted = statuses
    .filter(fn(s) { s.recoverable && !s.damaged_slices.is_empty() })
    .map(fn(s) { s.name })
  if wanted.is_empty() {
    return (Map([]), [])
  }
  let candidates = []
  let seen : Map[String, Bool] = Map([])
  for input in roots {
    let root = resolve_input(base, input)
    check_io(check_path(root))
    let files = []
    check_io(
      walk_files(root, ".", fn(relative) {
        files.push(resolve_input(root, relative))
      }),
    )
    for path in files {
      if seen.contains(path) {
        continue
      }
      if candidates.length() >= 4096 {
        fail("more than 4096 search candidates")
      }
      seen[path] = true
      guard size_of(path) is Some(length) else {
        fail("search input disappeared: " + path)
      }
      candidates.push((path, length))
    }
  }
  let found = set.find_replacements(wanted, candidates, chunk)
  for name in wanted {
    if found.get(name) is Some(path) {
      println("matched " + name + " <- " + path)
    }
  }
  (found, candidates)
}
