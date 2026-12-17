"""Map an RDF graph (N-Triples) onto simulated DNA strands and report statistics.

Pipeline
    1. Load triples and replace known IRI prefixes with short "@<n>" tags.
    2. Give every distinct RDF term an integer ID (terms are sorted first).
    3. Build the SPO, POS and OSP permutation index.
    4. Build a B-tree-like block index over the term IDs.
    5. Encode every block as strands:
       "A" = child addresses, "S" = dictionary text, "P" = ID pairs, "B" = bitmaps.
    6. Run a term lookup and print storage / I/O statistics.

Usage
    python rdf_dna_mapper.py                     # default dataset, next to this file
    python rdf_dna_mapper.py path/to/data.txt    # one of the supported datasets
    python rdf_dna_mapper.py --verbose           # also list the dictionary and index
    python rdf_dna_mapper.py --no-sample-triples # leave out the built-in demo triples

Requires: rdflib (only for convert_to_ntriples).
"""

import argparse
import csv
import math
import re
from itertools import count
from operator import itemgetter
from pathlib import Path
from textwrap import wrap

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DEFAULT_DATASET = "knowledge-organizations_202307.txt"

BLOCK_SIZE = 768               # fan-out of the block index
PAYLOAD_SIZE = 48             # data bytes carried by one strand
ADDRESSES_PER_STRAND = 8
PAIRS_PER_STRAND = 6
MAX_TERM_LENGTH = 256         # triples with a longer term are skipped
# "Strands above avg" threshold base, calibrated for the knowledge dataset.
# Other datasets: music 10959, authors 11580, films 7841, books 13002,
# authority 2930579.
AVERAGE_BASE = 159603

# ---------------------------------------------------------------------------
# Data tables
# ---------------------------------------------------------------------------
# file name -> (first tag number, prefixes in matching order)
PREFIXES = {
    "MusicArtist.txt": (10, [
        '<http://purl.org/ontology/mo/',
        'https://musicbrainz.org/artist/',
        'http://dbpedia.org/data/',
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#',
        '<http://www.w3.org/2000/01/rdf-schema#',
        '<http://www.connaissance.io/onto/biblio/',
        '<http://purl.org/dc/dcmitype/',
        'https://creativecommons.org/licenses/by-nc-sa/4.0/',
        '<http://www.w3.org/2002/07/owl#',
        'http://dbpedia.org/',
        'https://musicbrainz.org/',
        'https://musicbra.org/',
    ]),
    "authors.txt": (10, [
        '<http://www.connaissance.io/onto/biblio/authors#',
        'https://dbpedia.org/data/',
        'https://viaf.org/viaf/',
    ]),
    "films.txt": (10, [
        '<http://www.wikidata.org/entity/',
        '<http://xmlns.com/foaf/0.1/firstName>',
        '<http://xmlns.com/foaf/0.1/Person>',
        '<http://xmlns.com/foaf/0.1/familyName>',
        '<https://schema.org/name>',
        '<http://www.wikidata.org/prop/direct/P39>',
        '<http://data.linkedmdb.org/resource/film/',
        '<http://data.linkedmdb.org/resource/movie/initial_release_date>',
        '<http://data.linkedmdb.org/resource/movie/film>',
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>',
        '<http://www.w3.org/2000/01/rdf-schema#label>',
    ]),
    "books.txt": (10, [
        'http://www.worldcat.org/oclc/',
        '<http://www.connaissance.io/onto/biblio/books#',
        '<http://www.connaissance.io/onto/biblio/authors#',
        '<http://www.connaissance.io/onto/biblio/books>',
        '<http://www.connaissance.io/onto/biblio/authors>',
        '<http://www.connaissance.io/onto/biblio/bibliographica',
        '<http://www.connaissance.io/onto/biblio/',
        '<http://purl.org/dc/dcmitype/Dataset>',
        'https://creativecommons.org/licenses/by-nc-sa/4.0/',
        '<http://www.w3.org/2000/01/rdf-schema#label>',
        '<http://www.w3.org/2002/07/owl#imports>',
        '<http://www.w3.org/2002/07/owl#versionInfo>',
        '<http://schema.org/author>',
        '<http://schema.org/bookFormat>',
        '<http://schema.org/Paperback>',
        '<http://schema.org/isbn>',
        '<http://schema.org/Book>',
        '<http://schema.org/editor>',
        '<http://purl.org/dc/terms/title>',
        '<http://purl.org/dc/terms/creator>',
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>',
    ]),
    "knowledge-organizations_202307.txt": (10, [
        '<https://id.data.bl.uk/id/organization/',
        '<http://purl.org/dc/terms/',
        '<http://rdfs.org/ns/void#',
        '<http://schema.org/',
        '<http://sws.geonames.org/',
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#',
        '<http://www.w3.org/2000/01/rdf-schema#',
        '<https://id.data.bl.uk/doc/organization/',
        '<https://id.data.bl.uk/id/data/',
        '<http://www.w3.org/2000/01/rdf-schema#',
        '<http://www.w3.org/2002/07/owl#',
        '<http://www.wikidata.org/entity/',
        '<http://xmlns.com/foaf/0.1/',
        '<https://creativecommons.org/publicdomain/zero/1.0/>',
    ]),
    "BLICBasicBooks_sample.txt": (10, [
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>',
        '<http://www.w3.org/2000/01/rdf-schema#label>',
        '<http://xmlns.com/foaf/0.1/Person>',
        '<http://purl.org/dc/terms/type>',
        '<http://purl.org/dc/terms/title>',
        '<http://purl.org/dc/terms/identifier>',
        '<http://purl.org/dc/terms/subject>',
        '<http://purl.org/dc/terms/creator>',
        '<http://purl.org/dc/terms/hasVersion>',
        '<http://purl.org/dc/terms/language>',
        '<http://purl.org/dc/terms/extent>',
        '<http://purl.org/dc/terms/spatial>',
        '<http://id.loc.gov/',
        '<http://books.google.co.uk/',
        '<http://purl.org/ontology/bibo/',
        '<http://purl.org/ontology/bibo/issn>',
        '<http://purl.org/dc/terms/issued>',
        '<http://purl.org/dc/terms/alternative>',
        '<http://purl.org/dc/terms/description>',
        '<http://purl.org/dc/terms/contributor>',
        '<http://www.w3.org/2004/02/skos/core#inScheme>',
        '<http://www.w3.org/2004/02/skos/core#Concept>',
        '<http://purl.org/dc/terms/contributor>',
        '<http://rdvocab.info/Elements/placeOfPublication>',
        '<http://purl.org/dc/terms/isPartOf>',
        '<http://purl.org/dc/terms/publisher>',
        '<http://purl.org/dc/terms/relation>',
        '<http://purl.org/dc/terms/abstract>',
        '<http://iflastandards.info/ns/isbd/elements/P1016>',
        '<http://rdvocab.info/Elements/',
        '<http://books.google.com/books',
    ]),
    "BNBLODS_sample.txt": (10, [
        '<http://bnb.data.bl.uk/id/resource/',
        '<http://bnb.data.bl.uk/id/concept/',
        '<http://bnb.data.bl.uk/id/place/',
        '<http://bnb.data.bl.uk/id/agent/',
        '<http://bnb.data.bl.uk/id/organization/',
        '<http://bnb.data.bl.uk/id/concept/lcsh/',
        '<http://bnb.data.bl.uk/id/concept/place/',
        '<http://purl.org/dc/terms/',
        '<http://schema.org/',
        '<http://sws.geonames.org/',
        '<http://viaf.org/viaf/',
        '<http://iflastandards.info/ns/isbd/elements/',
        '<http://xmlns.com/foaf/0.1/Agent>',
        '<http://rdaregistry.info/Elements/u/',
        '<http://www.w3.org/2002/07/owl#',
        '<http://rdaregistry.info/termList/',
        '<http://rdaregistry.info/termList/',
        '<http://iflastandards.info/ns/isbd/elements/',
        '<http://purl.org/NET/c4dm/event.owl#',
        '<http://purl.org/NET/c4dm/event.owl#',
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#',
        '<http://www.w3.org/2000/01/rdf-schema#',
        '<http://xmlns.com/foaf/0.1/Person>',
        '<http://www.w3.org/2004/02/skos/core#',
        '<http://www.w3.org/2004/02/skos/core#',
        '<http://rdvocab.info/Elements/',
        '<http://rdaregistry.info/termList/',
        '<http://purl.org/NET/c4dm/event.owl#',
        '<http://www.bl.uk/schemas/bibliographic/blterms#',
        '<http://purl.org/ontology/bibo/',
        '<http://lexvo.org/id/iso639-3/eng>',
        '<http://id.loc.gov/authorities/',
        '<http://www.w3.org/ns/',
        '<http://xmlns.com/foaf/0.1/',
        '<http://reference.data.gov.uk/id/',
        '<http://bnb.data.bl.uk/id/',
        '<http://www.w3.org/2003/01/',
    ]),
    "BNBLODC_sample.txt": (10, [
        '<http://bnb.data.bl.uk/id/resource/',
        '<http://bnb.data.bl.uk/id/concept/',
        '<http://bnb.data.bl.uk/id/place/',
        '<http://bnb.data.bl.uk/id/agent/',
        '<http://bnb.data.bl.uk/id/organization/',
        '<http://bnb.data.bl.uk/id/concept/lcsh/',
        '<http://bnb.data.bl.uk/id/concept/place/',
        '<http://purl.org/dc/terms/',
        '<http://schema.org/',
        '<http://sws.geonames.org/',
        '<http://viaf.org/viaf/',
        '<http://iflastandards.info/ns/isbd/elements/',
        '<http://xmlns.com/foaf/0.1/Agent>',
        '<http://rdaregistry.info/Elements/u/',
        '<http://www.w3.org/2002/07/owl#',
        '<http://rdaregistry.info/termList/',
        '<http://rdaregistry.info/termList/',
        '<http://iflastandards.info/ns/isbd/elements/',
        '<http://purl.org/NET/c4dm/event.owl#',
        '<http://purl.org/NET/c4dm/event.owl#',
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#',
        '<http://www.w3.org/2000/01/rdf-schema#',
        '<http://xmlns.com/foaf/0.1/Person>',
        '<http://www.w3.org/2004/02/skos/core#',
        '<http://www.w3.org/2004/02/skos/core#',
        '<http://rdvocab.info/Elements/',
        '<http://rdaregistry.info/termList/',
        '<http://purl.org/NET/c4dm/event.owl#',
        '<http://www.bl.uk/schemas/bibliographic/blterms#',
        '<http://purl.org/ontology/bibo/',
        '<http://lexvo.org/id/iso639-3/eng>',
        '<http://id.loc.gov/authorities/',
        '<http://www.w3.org/ns/',
        '<http://xmlns.com/foaf/0.1/',
        '<http://reference.data.gov.uk/id/',
        '<http://bnb.data.bl.uk/id/',
        '<http://www.w3.org/2003/01/',
        '<http://www.wikidata.org/entity/',
        '<http://isni.org/',
        '<http://purl.org/vocab/bio/0.1/',
        '<http://id.loc.gov/vocabulary/languages/',
        '<http://lexvo.org/id/iso639-3/',
        '<http://reference.data.gov.uk/def/intervals/',
    ]),
    "rismAuthoritiesRDF.txt": (1, [
        '<http://data.rism.info/id/rismauthorities/',
        '<http://xmlns.com/foaf/0.1/',
        '<http://purl.org/ontology/bibo/',
        '<http://purl.org/dc/terms/',
        '<http://purl.org/dc/elements/1.1/',
        '<http://www.geonames.org/ontology#',
        '<http://www.w3.org/2002/07/owl#',
        '<http://www.w3.org/2006/',
        '<http://www.w3.org/1999/02/22-rdf-syntax-ns#',
        '<https://d-nb.info/standards/elementset/gnd#',
        '<http://www.w3.org/2002/07/owl#',
        '<http://rdvocab.info/Elements/',
        '<http://rdaregistry.info/Elements/u/',
        '<http://creativecommons.org/licenses/by/',
        '<https://creativecommons.org/ns#',
        '<http://metadataregistry.org/uri/schema/RDARelationshipsGR2/',
        '<https://viaf.org/viaf/',
        '<https://id.loc.gov/authorities/names/',
        '<https://d-nb.info/gnd/',
        '<https://goo.gl/',
        '<https://www.wikidata.org/wiki/',
        'https://rme.rilm.org/rme/',
        'https://www.catholic-hierarchy.org/',
        'https://weber-gesamtausgabe.de/',
        'https://www.deutsche-biographie.de/',
        'https://resolver.staatsbibliothek-berlin.de/',
        'https://rme.rilm.org/article?',
        'https://mgg-online.com/article?',
        'https://mgg-online.com/mgg/',
        'https://www.mgg-online.com/mgg/',
        'https://www.sophie-drinker-institut.de/',
        'https://moravianmusic.on.worldcat.org/',
        'https://mugi.hfmt-hamburg.de/',
        'https://muscat.rism.info/admin/',
        'https://www.oxfordmusiconline.com/grovemusic/view/10.1093/gmo/9781561592630.001.0001/',
        'https://muse.jhu.edu/',
        'https://zs.thulb.uni-jena.de/',
        'https://www.treccani.it/',
        'https://www.jstor.org/',
        'https://nbn-resolving.de/urn:nbn:de:',
        'https://nbn-resolving.org/urn/resolver.pl?urn=urn:nbn:de:',
        'https://nl.wikipedia.org/wiki/',
        'https://ojs.zrc-sazu.si/dmd/article/',
        'https://ojs.zrc-sazu.si/dmd',
        'https://opacplus.bsb-muenchen.de/',
        'https://pfarrerbuch.de/sachsen/',
        'https://reader.digitale-sammlungen.de/de/fs1/object/',
    ]),
}

# RISM: the first 21 prefixes are IRIs in <...>, so the closing ">" is dropped.
RISM_DATASET = "rismAuthoritiesRDF.txt"
RISM_BRACKETED_PREFIXES = 21

# Demo triples that are added to every dataset (see --no-sample-triples).
SAMPLE_TRIPLES = [
    ('Allen_Ginsberg', 'wikiPageUsesTemplate', 'Template:Infobox writer'),
    ('Allen_Ginsberg', 'influenced', 'John_Lennon'),
    ('Allen_Ginsberg', 'occupation', '”Writer, poet”@en'),
    ('Allen_Ginsberg', 'influences', 'Fyodor_Dostoyevsky'),
    ('Allen_Ginsberg', 'deathPlace', '”New York City, United States”@en'),
    ('Allen_Ginsberg', 'deathDate', '”1997-04-05”'),
    ('Allen_Ginsberg', 'birthPlace', '”Newark, New Jersey, United States”@en'),
    ('Allen_Ginsberg', 'birthDate', '”1926-06-03”'),
    ('Albert_Camus', 'wikiPageUsesTemplate', 'Template:Infobox philosopher'),
    ('Albert_Camus', 'influenced', 'Orhan_Pamuk'),
    ('Albert_Camus', 'influences', 'Friedrich_Nietzsche'),
    ('Albert_Camus', 'schoolTradition', 'Absurdism'),
    ('Albert_Camus', 'deathPlace', '”Villeblevin, Yonne, Burgundy, France”@en'),
    ('Albert_Camus', 'deathDate', '”1960-01-04”'),
    ('Albert_Camus', 'birthPlace', '”Drean, El Taref, Algeria”@en'),
    ('Albert_Camus', 'birthDate', '”1913-11-07'),
    ('Student49', 'telephone', '”xxx-xxx-xxxx”'),
    ('Student49', 'memberOf', 'http://www.Department3.University0.edu'),
    ('Student49', 'takesCourse', 'Course32'),
    ('Student49', 'name', '”UndergraduateStudent49”'),
    ('Student49', 'emailAddress', '”Student49@Department3.University0.edu”'),
    ('Student49', 'type', 'UndergraduateStudent'),
    ('Student10', 'telephone', '”xxx-xxx-xxxx”'),
    ('Student10', 'memberOf', 'http://www.Department3.University0.edu'),
    ('Student10', 'takesCourse', 'Course20'),
    ('Student10', 'name', '”UndergraduateStudent10”'),
    ('Student10', 'emailAddress', '”Student10@Department3.University0.edu”'),
    ('Student10', 'type', 'UndergraduateStudent'),
    ('SurgeryProcedure:236', 'hasCardiacValveAnatomyPathologyData', 'CardiacValveAnatomyPathologyData:70'),
    ('SurgeryProcedure:236', 'hasCardiacValveRepairProcedureData', 'CardiacValveRepairProcedureData:16'),
    ('SurgeryProcedure:236', 'SurgeryProcedureClass', '”cardiac valve”'),
    ('SurgeryProcedure:236', 'CardiacValveEtiology', '”other”'),
    ('SurgeryProcedure:236', 'CardiacValveEtiology', 'Event:184'),
    ('SurgeryProcedure:236', 'belongsToEvent', 'Event:184'),
    ('SurgeryProcedure:236', 'SurgeryProcedureDescription', '”pulmonary valve repair”'),
    ('SurgeryProcedure:236', 'CardiacValveStatusologyData', 'native'),
    ('SurgeryProcedure:104', 'hasCardiacValveAnatomyPathologyData', 'CardiacValveAnatomyPathologyData:35'),
    ('SurgeryProcedure:104', 'SurgeryProcedureClass', '”cardiac valve”'),
    ('SurgeryProcedure:104', 'CardiacValveEtiology', '”rheumatic”'),
    ('SurgeryProcedure:104', 'belongsToEvent', 'Event:81'),
    ('SurgeryProcedure:104', 'SurgeryProcedureDescription', '”mitral va”'),
]


# ---------------------------------------------------------------------------
# Loading and encoding
# ---------------------------------------------------------------------------
def convert_to_ntriples(source):
    """Convert an RDF file (e.g. Turtle) to an N-Triples .txt file beside it."""
    from rdflib import Graph

    graph = Graph()
    graph.parse(source)
    Path(source).with_suffix(".txt").write_text(
        graph.serialize(format="ntriples"), encoding="utf-8")


def load_triples(path):
    """Read [subject, predicate, object] rows, skipping dateTime and long terms."""
    triples = []
    with open(path, encoding="utf-8") as handle:
        for row in csv.reader(handle, delimiter=" "):
            # Kept exactly as in the original: commas inside literals also split.
            fields = " ".join(",".join(row).split("\t")).split(",")
            if len(fields) < 3 or "XMLSchema#dateTime" in fields[2]:
                continue
            triple = fields[:3]
            if all(len(term) <= MAX_TERM_LENGTH for term in triple):
                triples.append(triple)
    return triples


def replace_prefixes(dataset, triples):
    """Replace known prefixes by '@<tag>' suffixes; return (prefixes, triples)."""
    first_tag, prefixes = PREFIXES[dataset]
    cache = {}

    def shorten(term):
        if term not in cache:
            cache[term] = term
            for index, prefix in enumerate(prefixes):
                if term.startswith(prefix):
                    short = re.sub(prefix, "", term)
                    if dataset == RISM_DATASET and index < RISM_BRACKETED_PREFIXES:
                        short = short[:-1]
                    cache[term] = f"{short}@{first_tag + index}"
                    break
        return cache[term]

    return prefixes, [[shorten(term) for term in triple] for triple in triples]


def encode_terms(triples):
    """Assign IDs 1..n to the sorted distinct terms."""
    terms = sorted({term for triple in triples for term in triple})
    id_of = {term: number for number, term in enumerate(terms, 1)}
    term_of = dict(enumerate(terms, 1))
    encoded = [[id_of[term] for term in triple] for triple in triples]
    return term_of, encoded


def build_permutation_index(triples):
    """Return sorted SPO ('01'), POS ('10') and OSP ('11') rows."""
    rows = []
    for s, p, o in triples:
        rows += [(s, p, o, "01"), (p, o, s, "10"), (o, s, p, "11")]
    return sorted(rows)


def build_block_index(first_id, last_id):
    """Return (block, term_id, offset, child_block) rows, root block = 1.

    An empty ID range gets no block number. Block numbers therefore stay
    consecutive, which map_to_strands relies on (this was the KeyError bug).
    """
    addresses = count(1)
    rows = []

    def build(start, end):
        if start > end:
            return None
        address = next(addresses)
        if end - start <= BLOCK_SIZE:                      # leaf
            for offset, term_id in enumerate(range(start, end + 1), 1):
                rows.append((address, term_id, offset, None))
            return address
        span = math.ceil((end - start + 1) / BLOCK_SIZE)
        for offset, separator in enumerate(range(start, end + 1, span), 1):
            child = build(separator + 1, min(separator + span - 1, end))
            rows.append((address, separator, offset, child))
        return address

    build(first_id, last_id)
    return sorted(rows, key=itemgetter(0, 1, 2))


def attach_blocks(block_rows, index_rows):
    """Re-key index rows by the block and offset of their leading term."""
    location = {term_id: (block, offset) for block, term_id, offset, _ in block_rows}
    rows = []
    for key, first, second, kind in index_rows:
        block, offset = location[key]
        rows.append((block, first, second, offset, kind))
    return sorted(rows, key=itemgetter(0, 3, 1, 2, 4))


# ---------------------------------------------------------------------------
# Strand mapping
# ---------------------------------------------------------------------------
def chunked(items, size):
    return [items[start:start + size] for start in range(0, len(items), size)]


def map_to_strands(prefixes, term_of, block_rows, index_rows):
    """Return {block: [[strand_type, payload, sequence_number], ...]}."""
    block_terms, addresses = {}, []
    for block, term_id, _, child in block_rows:
        block_terms.setdefault(block, []).append(term_of[term_id])
        if block == 1:
            addresses.append(child)

    rows_by_block = {}
    for row in index_rows:
        rows_by_block.setdefault(row[0], []).append(row[1:])

    strands = {}
    index_count = dictionary_count = 0
    base_ids = {}            # dictionary of block 1, shared by all other blocks
    previous_offset = 0      # deliberately carried across blocks

    for block, rows in rows_by_block.items():
        current = []
        if block == 1:
            current = [["A", part, n] for n, part in
                       enumerate(chunked(addresses, ADDRESSES_PER_STRAND))]
            index_count += len(current)
            local_ids = {term: n for n, term in enumerate(block_terms[1], 1)}
            next_id = len(local_ids)
            text = ["$" + term for term in local_ids]
        else:
            local_ids = base_ids.copy()
            next_id = len(base_ids) + len(prefixes)
            text = []

        def lookup(term):
            nonlocal next_id
            if term not in local_ids:
                next_id += 1
                local_ids[term] = next_id
                text.append("$" + term)
            return local_ids[term]

        if block != 1:
            # Store a term, or a back-reference if block 1 already holds it.
            for term in block_terms[block]:
                if term in local_ids:
                    text.append(f"$@{local_ids[term]}")
                else:
                    lookup(term)

        pairs, types, offsets = [], [], []
        for first, second, offset, kind in rows:
            pairs.append((lookup(term_of[first]), lookup(term_of[second])))
            types.append(kind)
            offsets.append("1" if offset == previous_offset else "01")
            previous_offset = offset

        if block == 1:
            base_ids = local_ids
            text += ["$" + prefix for prefix in prefixes]

        dictionary = wrap("".join(text), PAYLOAD_SIZE)
        current += [["S", part, n] for n, part in enumerate(dictionary)]
        pair_parts = chunked(pairs, PAIRS_PER_STRAND)
        current += [["P", part, n] for n, part in enumerate(pair_parts)]
        bitmap = wrap("".join(types) + "000" + "".join(offsets), PAYLOAD_SIZE * 8)
        current += [["B", part, n] for n, part in enumerate(bitmap)]

        strands[block] = current
        dictionary_count += len(dictionary)
        index_count += len(pair_parts) + len(bitmap)

    total = index_count + dictionary_count
    print(f"Indexing strands:   {100 * index_count / total:.2f} %")
    print(f"Dictionary strands: {100 * dictionary_count / total:.2f} %")
    print(f"Total strands:      {total}")
    return strands


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------
def unpack_block(strands):
    """Join the payloads of one block by strand type."""
    addresses, pairs, text, bitmap = [], [], "", ""
    for kind, payload, _ in strands:
        if kind == "A":
            addresses += payload
        elif kind == "S":
            text += payload
        elif kind == "P":
            pairs += payload
        else:
            bitmap += payload
    return addresses, pairs, text.split("$"), bitmap


def bitmap_offsets(bitmap, pairs):
    """Return the offset bits of a block bitmap.

    The bitmap is 2 type bits per pair, then "000", then the offset bits, so it
    is cut by length. Searching for "000" can match one position early.
    """
    offsets = bitmap[2 * len(pairs) + 3:]
    # A block may continue the previous block's offset and carry no leading "0".
    return offsets if offsets.startswith("0") else "0" + offsets


def decode_rows(offset_bits, subjects, first_subject, pairs, dictionary):
    """Expand a block's offset bitmap into (position, subject, term, term)."""
    rows = []
    subject, next_subject, pair = "", first_subject, iter(pairs)
    for position, bit in enumerate(offset_bits):
        if bit == "0":
            subject = subjects[next_subject]
            next_subject += 1
        else:
            first, second = next(pair)
            rows.append((position, subject, dictionary[first], dictionary[second]))
    return rows


def query_term(strands, term):
    """Look a term up in block 1, then in the child block it points to."""
    addresses, pairs, words, bitmap = unpack_block(strands[1])
    target = None
    for index, word in enumerate(words[1:len(addresses) + 1]):
        if word == term:
            print("String found in the first block")
        elif term > word:
            target = addresses[index]

    dictionary = dict(enumerate(words))
    offset_bits = bitmap_offsets(bitmap, pairs)
    matches = decode_rows(offset_bits, dictionary, 1, pairs, dictionary)

    if target is not None and target != 1:
        _, pairs, words, bitmap = unpack_block(strands[target])
        entries = [word for word in words if word]
        next_id = len(dictionary)
        for word in entries:
            if not word.startswith("@"):
                dictionary[next_id] = word
                next_id += 1
        offset_bits = bitmap_offsets(bitmap, pairs)
        matches += decode_rows(offset_bits, entries, 0, pairs, dictionary)
    return matches


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def print_statistics(dataset, strands, term_count, triple_count):
    sizes = [len(block) for block in strands.values()]
    total, blocks = sum(sizes), max(strands)
    first, smallest = sizes[0], min(sizes)
    largest = max(sizes[1:], default=0)
    average = total // blocks
    threshold = int(2 * (AVERAGE_BASE / BLOCK_SIZE))
    above = sum(size > threshold for size in sizes)

    def share(value):
        return f"{100 * value / total:.2f} %"

    report = [
        ("File name", dataset),
        ("Total RDF terms", term_count),
        ("Total RDF triples", triple_count),
        ("Block size", BLOCK_SIZE),
        ("Total blocks", blocks),
        ("Total strands", total),
        ("Strands above avg", f"{100 * above / blocks:.2f} %"),
        ("Total memory mapping", f"{total * PAYLOAD_SIZE / 1024 ** 2:.2f} MB"),
        ("First block size", first),
        ("Min block size", smallest),
        ("Max block size", largest),
        ("Avg block size", average),
        ("First query min I/O", share(first + smallest)),
        ("First query max I/O", share(first + largest)),
        ("First query avg I/O", share(first + average)),
        ("Subsequent query min I/O", share(smallest)),
        ("Subsequent query max I/O", share(largest)),
        ("Subsequent query avg I/O", share(average)),
    ]
    print("\n" + " Mapping and query statistics ".center(80, "#"))
    for label, value in report:
        print(f"{label:.<28}: {value}")
    print("#" * 80)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", nargs="?", type=Path,
                        default=Path(__file__).with_name(DEFAULT_DATASET))
    parser.add_argument("--query", default="birthPlace", help="term to look up")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--no-sample-triples", action="store_true")
    args = parser.parse_args()
    if args.input.name not in PREFIXES:
        parser.error("unsupported dataset; expected one of: " + ", ".join(PREFIXES))
    if not args.input.is_file():
        parser.error(f"file not found: {args.input}")
    return args


def main():
    args = parse_arguments()
    dataset = args.input.name

    print("Loading graph data...")
    samples = [] if args.no_sample_triples else [list(t) for t in SAMPLE_TRIPLES]
    prefixes, triples = replace_prefixes(
        dataset, samples + load_triples(args.input))

    print("Encoding terms and building indexes...")
    term_of, encoded = encode_terms(triples)
    index_rows = build_permutation_index(encoded)
    block_rows = build_block_index(1, len(term_of))
    index_rows = attach_blocks(block_rows, index_rows)
    if args.verbose:
        for number, term in term_of.items():
            print(number, term)
        for row in index_rows:
            print(*row)

    print("Mapping to strands...")
    strands = map_to_strands(prefixes, term_of, block_rows, index_rows)

    print("Running query...")
    matches = query_term(strands, args.query)
    print(f"Rows decoded by the query: {len(matches)}")

    print_statistics(dataset, strands, len(term_of), len(encoded))


if __name__ == "__main__":
    main()