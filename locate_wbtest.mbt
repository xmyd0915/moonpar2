///|
test "locate renamed copies by content, using bounded reads and sharing identical files" {
  let size = 1048576 + 20000
  let original = Bytes::make(size, b'x')
  let clash = Bytes::makei(size, fn(i) {
    if i == size - 1 {
      b'y'
    } else {
      b'x'
    }
  })
  let names = ["photos/first", "副本/second"]
  let set = read_set([
    create(names.map(name => (name, original)), recovery_blocks=1),
  ])
  let candidates = [
    ("wrong size", 5UL),
    ("wrong prefix", size.to_uint64()),
    ("same prefix", size.to_uint64()),
    ("renamed", size.to_uint64()),
    ("later copy", size.to_uint64()),
  ]
  let counts : Map[String, Int32] = Map([])
  let found = set.find_replacements(names, candidates, (key, at, n) => {
    assert_true(n > 0 && n <= 1048576)
    counts[key] = counts.get(key).unwrap_or(0) + n
    let start = at.to_int()
    match key {
      "wrong prefix" => Bytes::make(n, b'z')
      "same prefix" => clash[start:start + n].to_owned()
      "renamed" => original[start:start + n].to_owned()
      _ => fail("unnecessary candidate read")
    }
  })
  assert_eq(counts["wrong prefix"], 16384)
  assert_eq(counts["same prefix"], size)
  assert_eq(counts["renamed"], size)
  assert_eq(found[names[0]], "renamed")
  assert_eq(found[names[1]], "renamed")
}

///|
test "locate validates its inputs and can identify an empty object without a read" {
  let set = read_set([create([("empty", b""), ("note", b"abcd")], width=4)])
  assert_eq(
    set.find_replacements(["empty"], [("empty-copy", 0UL)], (_, _, _) => {
      fail("unexpected read")
    })["empty"],
    "empty-copy",
  )
  assert_true(
    try {
      ignore(set.find_replacements(["unknown"], [], (_, _, _) => b""))
      false
    } catch {
      _ => true
    },
  )
  assert_true(
    try {
      ignore(
        set.find_replacements(["note"], [("short", 4UL)], (_, _, _) => b"abc"),
      )
      false
    } catch {
      _ => true
    },
  )
}
