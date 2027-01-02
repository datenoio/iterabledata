@0xbf5147cbbecf40c1;
# The Cap'n Proto schema of all tests. pycapnp aborts the process when it loads a schema ID again
# from another path, so tests must load this file and not a copy of it.

struct Person {
  id @0 :UInt32;
  name @1 :Text;
  photo @2 :Data;
}

struct Album {
  title @0 :Text;
  photos @1 :List(Data);
}

enum Color {
  red @0;
  green @1;
}

struct Address {
  city @0 :Text;
  zip @1 :UInt32;
}

struct Contact {
  union {
    email @0 :Text;
    address @1 :Address;
    none @2 :Void;
  }
  label @3 :Text;
}

struct Order {
  color @0 :Color;
  score @1 :Float32;
  address @2 :Address;
  addresses @3 :List(Address);
  tags @4 :List(Text);
  matrix @5 :List(List(Int16));
  colors @6 :List(Color);
  blobs @7 :List(Data);
  contact @8 :Contact;
  size :group {
    width @9 :Int8;
    height @10 :Int8;
  }
  payment :union {
    card @11 :UInt64;
    cash @12 :Void;
    transfer :group {
      bank @13 :Text;
      days @14 :UInt8;
    }
  }
  which @15 :Text;
  any @16 :AnyPointer;
}
