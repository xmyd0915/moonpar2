///|
/// Find complete, possibly renamed copies of the requested archive members.
/// Candidate pairs contain a caller-defined source key and its observed length.
/// The returned map points from archive name to the first matching source key.
/// FileDesc length and prefix MD5 filter candidates before the whole-file MD5.
pub fn RecoverySet::find_replacements(
  self : RecoverySet,
  wanted : Array[String],
  candidates : Array[(String, UInt64)],
  reader : (String, UInt64, Int32) -> Bytes raise,
) -> Map[String, String] raise {
  let requested : Map[String, Bool] = Map([])
  for name in wanted {
    requested[name] = true
  }
  // length -> first 16 KiB MD5 -> whole-file MD5 -> original names
  let pending : Map[UInt64, Map[Bytes, Map[Bytes, Array[String]]]] = Map([])
  for entry in self.members {
    if requested.contains(entry.name) {
      let prefixes = pending.get_or_init(entry.length, () => Map([]))
      let hashes = prefixes.get_or_init(entry.desc[32:48].to_owned(), () => {
        Map([])
      })
      hashes.get_or_init(entry.hash, () => []).push(entry.name)
      requested.remove(entry.name)
    }
  }
  if !requested.is_empty() {
    fail("unknown recovery set member in replacement search")
  }
  let found : Map[String, String] = Map([])
  for (source, length) in candidates {
    if pending.is_empty() {
      break
    }
    guard pending.get(length) is Some(prefixes) else { continue }
    let prefix_length = minimum(length, 16384UL).to_int()
    let prefix = if prefix_length == 0 {
      b""
    } else {
      read_exact(reader, source, 0UL, prefix_length)
    }
    let prefix_hash = md5(prefix)
    guard prefixes.get(prefix_hash) is Some(hashes) else { continue }
    let mut offset = prefix_length.to_uint64()
    let full_hash = if offset == length {
      prefix_hash
    } else {
      let digest = Digest::new()
      digest.update(prefix)
      while offset < length {
        let size = minimum(length - offset, 1048576UL).to_int()
        digest.update(read_exact(reader, source, offset, size))
        offset = offset + size.to_uint64()
      }
      digest.finish()
    }
    if hashes.remove_and_get(full_hash) is Some(names) {
      for name in names {
        found[name] = source
      }
      if hashes.is_empty() {
        prefixes.remove(prefix_hash)
      }
      if prefixes.is_empty() {
        pending.remove(length)
      }
    }
  }
  found
}
