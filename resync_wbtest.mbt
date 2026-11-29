///|
test "recover duplicated and overlapping slices, including the short tail, without parity" {
  let original = b"abcdabcdab"
  let set = read_set([split_volume(create([("docs/a", original)], width=4))[0]])
  let edited = b"xxxxxxabcdzzab!"
  let size : (String) -> UInt64? raise = _ => Some(edited.length().to_uint64())
  let read : (String, UInt64, Int32) -> Bytes raise = (_, pos, n) => {
    edited[pos.to_int():pos.to_int() + n].to_owned()
  }
  assert_eq(set.verify_stream(size, read)[0].damaged_slices, [0, 1, 2])
  let statuses = set.verify_stream(size, read, resync=true)
  assert_false(statuses[0].healthy)
  assert_eq(statuses[0].damaged_slices, [])
  assert_true(set.plan_repair(statuses).state is Repairable)
  let out = @buffer.Buffer()
  set.repair_stream(
    size,
    read,
    (name, at, b) => {
      assert_eq(name, "docs/a")
      assert_eq(at, out.length().to_uint64())
      out.write_bytesview(b)
    },
    resync=true,
  )
  assert_eq(out.to_bytes(), original)
}

///|
test "matching CRC32 with a different MD5 is insufficient to identify a shifted slice" {
  let expected = b"\xfa\x3c\xfb\x3f\x1b\xb8\x23\xaa"
  let collision = b"\xaf\x84\xd3\x1d\x6d\x07\x80\x15"
  assert_eq(crc32(expected), 0xfc919ce1U)
  assert_eq(crc32(collision), 0xfc919ce1U)
  let set = read_set([split_volume(create([("a", expected)], width=8))[0]])
  let input = b"!\xaf\x84\xd3\x1d\x6d\x07\x80\x15"
  let statuses = set.verify_stream(
    _ => Some(9UL),
    (_, at, n) => input[at.to_int():at.to_int() + n].to_owned(),
    resync=true,
  )
  assert_eq(statuses[0].damaged_slices, [0])
  assert_true(set.plan_repair(statuses).state is Insufficient)
}

///|
test "two distinct wanted slices with the same CRC32 can both be recovered" {
  let original = b"\xfa\x3c\xfb\x3f\x1b\xb8\x23\xaa\xaf\x84\xd3\x1d\x6d\x07\x80\x15"
  let swapped = b"\xaf\x84\xd3\x1d\x6d\x07\x80\x15\xfa\x3c\xfb\x3f\x1b\xb8\x23\xaa"
  let set = read_set([split_volume(create([("a", original)], width=8))[0]])
  let out = @buffer.Buffer()
  set.repair_stream(
    _ => Some(16UL),
    (_, at, n) => swapped[at.to_int():at.to_int() + n].to_owned(),
    (_, _, bytes) => out.write_bytesview(bytes),
    resync=true,
  )
  assert_eq(out.to_bytes(), original)
}

///|
test "overlapping windows cross a scan read boundary without a whole-file read" {
  let original = b"abcdefghij"
  let set = read_set([split_volume(create([("a", original)], width=8))[0]])
  let prefix = 262143
  let actual = prefix + original.length() + 9
  let mut max_read = 0
  let read : (String, UInt64, Int32) -> Bytes raise = (_, pos, n) => {
    if n > max_read {
      max_read = n
    }
    assert_true(pos + n.to_uint64() <= actual.to_uint64())
    Bytes::makei(n, fn(i) {
      let at = pos.to_int() + i - prefix
      if at >= 0 && at < original.length() {
        original[at]
      } else {
        b'!'
      }
    })
  }
  let out = @buffer.Buffer()
  set.repair_stream(
    _ => Some(actual.to_uint64()),
    read,
    (_, _, b) => out.write_bytesview(b),
    resync=true,
  )
  assert_eq(out.to_bytes(), original)
  assert_true(max_read <= 262144)
}

///|
test "a prefix insertion can recover a slice above four GiB with range reads" {
  let original = b"abcdefgh"
  let set = read_set([split_volume(create([("a", original)], width=8))[0]])
  let start = 4294967300UL
  let read : (String, UInt64, Int32) -> Bytes raise = (_, at, n) => {
    assert_eq(n, 8)
    if at == 0UL {
      b"XXXXXXXX"
    } else {
      assert_eq(at, start)
      original
    }
  }
  let out = @buffer.Buffer()
  set.repair_stream(
    _ => Some(start + 8UL),
    read,
    (_, at, bytes) => {
      assert_eq(at, 0UL)
      out.write_bytesview(bytes)
    },
    resync=true,
  )
  assert_eq(out.to_bytes(), original)
}

///|
test "shifted input that changes during output is rejected" {
  let set = read_set([split_volume(create([("a", b"abcdefgh")], width=4))[0]])
  let mut input = b"!abcdefgh"
  let result = try {
    set.repair_stream(
      _ => Some(9UL),
      (_, at, n) => input[at.to_int():at.to_int() + n].to_owned(),
      (_, _, _) => input = b"!abcdxxxx",
      resync=true,
    )
    true
  } catch {
    _ => false
  }
  assert_false(result)
}
