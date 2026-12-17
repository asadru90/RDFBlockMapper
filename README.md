# RDF to DNA Strand Mapper

`rdf_dna_mapper.py` maps an RDF graph onto **simulated** DNA strands and reports how many strands (and how much payload) the mapping needs.

## How it works

1. Load triples and replace known IRI prefixes with short `@<n>` tags.
2. Give every distinct RDF term an integer ID (terms are sorted first).
3. Build three permutation indexes: SPO (`01`), POS (`10`) and OSP (`11`).
4. Build a B-tree-like block index over the term IDs.
5. Encode each block as strands.
6. Run a term lookup and print storage and I/O statistics.

| Strand type | Content |
|---|---|
| `A` | Child block addresses (first block only) |
| `S` | Dictionary text |
| `P` | Pairs of term IDs |
| `B` | Bitmap: index types, `000`, then subject offsets |

## Requirements

- Python 3 (tested with 3.13)
- No third-party packages are needed to run the mapper
- `rdflib` only if you convert other RDF formats: `pip install rdflib`

## Usage

Put the dataset in the same folder as the script, then run:

```bash
python rdf_dna_mapper.py
```

| Command | Effect |
|---|---|
| `python rdf_dna_mapper.py path/to/books.txt` | Use another supported dataset |
| `python rdf_dna_mapper.py --query birthPlace` | Choose the term to look up (default: `birthPlace`) |
| `python rdf_dna_mapper.py --verbose` | Also print the dictionary and index rows |
| `python rdf_dna_mapper.py --no-sample-triples` | Leave out the built-in demo triples |

## Input

An N-Triples text file. The file name selects the prefix table, so it must be one of:

- `knowledge-organizations_202307.txt` (default)
- `MusicArtist.txt`
- `authors.txt`
- `films.txt`
- `books.txt`
- `BLICBasicBooks_sample.txt`
- `BNBLODS_sample.txt`
- `BNBLODC_sample.txt`
- `rismAuthoritiesRDF.txt`

Triples with an `XMLSchema#dateTime` object, or with a term longer than 256 characters, are skipped.

To convert a Turtle or RDF/XML file to N-Triples (this writes a `.txt` file beside it):

```bash
python -c "from rdf_dna_mapper import convert_to_ntriples as c; c('books.ttl')"
```

## Settings

Edit these constants near the top of the script.

| Constant | Default | Meaning |
|---|---|---|
| `BLOCK_SIZE` | 8 | Fan-out of the block index |
| `PAYLOAD_SIZE` | 48 | Data bytes per strand |
| `ADDRESSES_PER_STRAND` | 8 | Addresses in one `A` strand |
| `PAIRS_PER_STRAND` | 6 | ID pairs in one `P` strand |
| `MAX_TERM_LENGTH` | 256 | Longest term accepted |
| `AVERAGE_BASE` | 159603 | Base for the "Strands above avg" threshold (set for the knowledge dataset) |

## Reference results

Knowledge-organizations dataset, demo triples included:

| Block size | Blocks | Strands | Memory (MB) |
|---|---|---|---|
| 8 | 4,177 | 202,602 | 9.27 |
| 16 | 4,113 | 194,357 | 8.90 |
| 32 | 1,026 | 181,030 | 8.29 |
| 64 | 3,838 | 186,762 | 8.55 |
| 128 | 11,305 | 205,733 | 9.42 |
| 256 | 255 | 167,433 | 7.66 |
| 512 | 503 | 161,571 | 7.40 |
| 768 | 754 | 159,646 | 7.31 |

## Known limitations

- **Demo triples are included by default.** 41 sample rows are added to every dataset. Use `--no-sample-triples` for results from your data only.
- **Values containing commas are truncated** at the first comma.
- **Spaces can be lost** where text is split into strands.
- **Only the first block stores child addresses**, so deeper blocks cannot be reached by a lookup.
- **Query results are not validated.** Do not rely on the decoded rows.
- **Very small block sizes** (such as 2) fail for some query terms.
- The "I/O" figures are calculated from block sizes, not measured from the query.
