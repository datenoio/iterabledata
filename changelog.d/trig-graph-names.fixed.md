- **TriG records have the name of the graph in `graph`.** The value was debug text of `rdflib`, such as
  `<http://example.org/g1> a rdfg:Graph;rdflib:storage [...]`, and it was the same for the default graph and all
  graphs with a blank node as the name. Now it is the URI or the blank-node identifier of the graph.
  - It is `None` for the default graph. N-Quads records have no `graph` in this case, so `.get("graph")` gives
    `None` for both formats.
- **N3 formulas are given as N3 text.** The value was debug text of `rdflib` without the statements of the formula.
  Now `{ ?x ex:knows ?y }` gives `{ ?x <http://example.org/knows> ?y }`. The statements of a formula give no records
  of their own, as before.
