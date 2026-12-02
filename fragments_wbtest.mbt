///|
test "two partial objects provide shared slices and different short tails across members" {
  let files = [("docs/a", b"ABCDWXYZxy"), ("photos/b", b"ABCDlmnozzz")]
  let set = read_set([split_volume(create(files, width=4))[0]])
  let data = Map([("part-a", b"!ABCD?xy/zzz."), ("part-b", b"!lmno?WXYZ!")])
  let read : (String, UInt64, Int32) -> Bytes raise = (key, at, n) => {
    guard data.get(key) is Some(b) else { fail("unexpected candidate " + key) }
    b[at.to_int():at.to_int() + n].to_owned()
  }
  let candidates = [
    ("empty", 0UL),
    ("part-a", 13UL),
    ("part-b", 11UL),
    ("unused", 99UL),
  ]
  let statuses = set.verify(Map([]))
  let plan = set.plan_with_fragments(statuses, candidates, read)
  assert_eq(plan.missing_slices, 0)
  assert_eq(plan.damaged_files, 2)
  assert_eq(plan.available_recovery_slices, 0)
  assert_true(plan.state is Repairable)
  for s in statuses {
    assert_true(s.missing)
  }
  let result : Map[String, @buffer.Buffer] = Map([])
  set.repair_stream(
    _ => None,
    read,
    (name, at, bytes) => {
      let file = result.get_or_init(name, () => @buffer.Buffer())
      assert_eq(at, file.length().to_uint64())
      file.write_bytesview(bytes)
    },
    candidates~,
  )
  for (name, expected) in files {
    assert_eq(result[name].to_bytes(), expected)
  }
}

///|
test "native and external blocks combine with one parity block" {
  let original = b"abcdefghijklmno"
  let set = read_set([create([("doc", original)], width=4, recovery_blocks=1)])
  let data = Map([("doc", b"abcd!"), ("piece", b"!efgh??mno!")])
  let size : (String) -> UInt64? raise = _ => Some(5UL)
  let read : (String, UInt64, Int32) -> Bytes raise = (key, at, n) => {
    data[key][at.to_int():at.to_int() + n].to_owned()
  }
  let status = set.verify_stream(size, read)
  assert_eq(set.plan_repair(status).missing_slices, 3)
  let candidates = [("piece", 11UL)]
  let plan = set.plan_with_fragments(status, candidates, read)
  assert_eq(plan.missing_slices, 1)
  assert_eq(plan.independent_recovery_slices, 1)
  let out = @buffer.Buffer()
  set.repair_stream(
    size,
    read,
    (_, _, b) => out.write_bytesview(b),
    candidates~,
  )
  assert_eq(out.to_bytes(), original)
}

///|
test "a fragment that changes while writing cannot be published as a repaired file" {
  let set = read_set([split_volume(create([("a", b"abcdefgh")], width=4))[0]])
  let mut part = b"!abcdefgh"
  let mut writes = 0
  let succeeded = try {
    set.repair_stream(
      _ => None,
      (key, at, n) => {
        assert_eq(key, "piece")
        part[at.to_int():at.to_int() + n].to_owned()
      },
      (_, _, _) => {
        writes = writes + 1
        part = b"!abcdxxxx"
      },
      candidates=[("piece", 9UL)],
    )
    true
  } catch {
    _ => false
  }
  assert_true(writes > 0)
  assert_false(succeeded)
}

///|
test "CRC collisions in a different object do not supply a protected slice" {
  let original = b"\xfa\x3c\xfb\x3f\x1b\xb8\x23\xaa"
  let wrong = b"!\xaf\x84\xd3\x1d\x6d\x07\x80\x15"
  let right = b"?\xfa\x3c\xfb\x3f\x1b\xb8\x23\xaa"
  let set = read_set([split_volume(create([("a", original)], width=8))[0]])
  let statuses = set.verify(Map([]))
  let read : (String, UInt64, Int32) -> Bytes raise = (key, at, n) => {
    let b = if key == "wrong" { wrong } else { right }
    b[at.to_int():at.to_int() + n].to_owned()
  }
  assert_eq(crc32(wrong[1:]), crc32(right[1:]))
  let rejected = set.plan_with_fragments(statuses, [("wrong", 9UL)], read)
  assert_true(rejected.state is Insufficient)
  let both = [("wrong", 9UL), ("right", 9UL)]
  let out = @buffer.Buffer()
  set.repair_stream(
    _ => None,
    read,
    (_, _, b) => out.write_bytesview(b),
    candidates=both,
  )
  assert_eq(out.to_bytes(), original)
}

///|
test "healthy and check-only members do not cause candidate reads" {
  let set = read_set([
    create([("a", b"good")], width=4, non_recovery_files=[("catalog", b"note")]),
  ])
  let statuses = set.verify(Map([("a", b"good")]))
  let plan = set.plan_with_fragments(statuses, [("offline", 1000000UL)], (
    _,
    _,
    _,
  ) => fail("unexpected read"))
  assert_eq(plan.missing_slices, 0)
  assert_eq(plan.check_only_damaged_files, 1)
  assert_true(plan.state is Healthy)
}
