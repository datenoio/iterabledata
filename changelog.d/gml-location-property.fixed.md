- **GML properties named `location` or `geometry` are no longer lost.** Elements with these names, and with
  `geometryProperty`, `boundedBy`, `Point` and the other names of geometries, were left out whatever they had,
  without an error. Now they are left out only if they hold just a GML geometry or nothing. So the records read
  from affected files get more properties: `<app:location>Berlin</app:location>` gives `{"location": "Berlin"}`.
