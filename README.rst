qs-codec
========


.. image:: https://raw.githubusercontent.com/techouse/qs_codec/main/logo.png
   :alt: qs-codec
   :width: 256
   :align: center

A query string encoding and decoding library for Python.

Ported from `qs <https://www.npmjs.com/package/qs>`__ for JavaScript.

|PyPI - Version| |PyPI - Downloads| |PyPI - Status| |PyPI - Python Version| |PyPy Support| |PyPI - Format|
|Test| |CodeQL| |Publish| |Docs| |codecov| |Codacy| |OpenSSF| |Black| |flake8| |mypy| |pylint| |isort| |bandit|
|License| |Contributor Covenant| |GitHub Sponsors| |GitHub Repo stars|

Highlights
----------

- Nested dictionaries & lists: ``foo[bar][baz]=qux`` ⇄ ``{'foo': {'bar': {'baz': 'qux'}}}``.
- Multiple list formats: INDICES (``a[0]=x``), BRACKETS (``a[]=x``), REPEAT (``a=x&a=y``), COMMA (``a=x,y``) with optional comma round-trip.
- Dot-notation: parse/encode keys like ``a.b=c`` as nested; option to **encode dots in keys** when using dot notation.
- Charset handling: UTF-8 (default) and Latin-1; optional **charset sentinel** (``utf8=✓``) to auto-detect encoding.
- Pluggable hooks: custom ``encoder``/``decoder`` callables; options to sort keys, filter output, and control percent-encoding (keys-only, values-only).
- Nulls & empties: ``strict_null_handling`` and ``skip_nulls``; support for empty lists/arrays when desired.
- Dates: ``serialize_date`` for ISO 8601 or custom (e.g., UNIX timestamp).
- Safety limits: configurable decode depth and encode max depth, parameter limit, and list element limit; optional strict-depth errors; duplicate-key strategies (combine/first/last).
- Extras: numeric entity decoding (e.g. ``&#9786;`` → ☺), alternate delimiters/regex, and query-prefix helpers.

Compatibility
-------------

- CPython 3.8–3.15 (default tox envs).
- PyPy 3.8–3.12 (run ``tox -e pypy3.8`` through ``tox -e pypy3.12`` locally; CI mirrors this matrix).

Usage
-----

A simple usage example:

.. code:: python

   import qs_codec as qs

   # Encoding
   assert qs.encode({'a': 'b'}) == 'a=b'

   # Decoding
   assert qs.decode('a=b') == {'a': 'b'}

Compared with ``urllib.parse``
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The standard library's
`urlencode <https://docs.python.org/3/library/urllib.parse.html#urllib.parse.urlencode>`__,
`parse_qs <https://docs.python.org/3/library/urllib.parse.html#urllib.parse.parse_qs>`__,
and
`parse_qsl <https://docs.python.org/3/library/urllib.parse.html#urllib.parse.parse_qsl>`__
are designed for conventional flat ``application/x-www-form-urlencoded``
data. Use ``qs_codec`` when the query represents nested dictionaries or lists,
must interoperate with Node ``qs``, or needs configurable list, duplicate, null,
or resource-limit behavior.

``urlencode`` can expand a flat sequence into repeated keys with
``doseq=True``, which corresponds to ``ListFormat.REPEAT``. It does not
recursively encode nested mappings; ``qs.encode`` uses bracket or dot paths
instead:

.. code:: python

   from urllib.parse import urlencode

   import qs_codec as qs

   assert urlencode({'tags': ['a', 'b']}, doseq=True) == 'tags=a&tags=b'
   assert qs.encode(
       {'tags': ['a', 'b']},
       qs.EncodeOptions(list_format=qs.ListFormat.REPEAT),
   ) == 'tags=a&tags=b'
   assert qs.encode(
       {'filter': {'name': 'Jane'}},
   ) == 'filter%5Bname%5D=Jane'

The encoding defaults also differ: ``urlencode`` emits spaces as ``+`` and
uses Python scalar spellings such as ``True`` and ``None``; ``qs.encode`` uses
``%20``, lowercase booleans, and an empty value for ``None`` by default.

On decode, ``parse_qs`` returns a dictionary whose values are always lists,
while ``parse_qsl`` returns an ordered list of name/value pairs and preserves
interleaved duplicate keys. Both treat bracket expressions as literal key
names, drop blank values unless ``keep_blank_values=True``, and collapse a
name-only token and an explicit empty value to the same empty string.
``qs.decode`` normally returns a scalar for one value, reconstructs bracket
paths, and can preserve that null distinction:

.. code:: python

   from urllib.parse import parse_qs, parse_qsl

   import qs_codec as qs

   query = 'a=1&b=2&a=3&filter%5Bname%5D=Jane&flag&empty='

   assert parse_qs(query, keep_blank_values=True) == {
       'a': ['1', '3'],
       'b': ['2'],
       'filter[name]': ['Jane'],
       'flag': [''],
       'empty': [''],
   }
   assert parse_qsl(query, keep_blank_values=True) == [
       ('a', '1'),
       ('b', '2'),
       ('a', '3'),
       ('filter[name]', 'Jane'),
       ('flag', ''),
       ('empty', ''),
   ]
   assert qs.decode(
       query,
       qs.DecodeOptions(strict_null_handling=True),
   ) == {
       'a': ['1', '3'],
       'b': '2',
       'filter': {'name': 'Jane'},
       'flag': None,
       'empty': '',
   }

All three decoders leave primitive values as strings. ``parse_qs`` and
``qs.decode`` combine repeated flat keys under their default behavior;
``parse_qsl`` instead retains each pair in input order. The standard-library
parsers offer ``max_num_fields``; ``qs.decode`` additionally provides default
parameter, nesting-depth, and list limits plus configurable duplicate handling.

Use ``parse_qsl`` when flat pair order or duplicate interleaving matters, but
not as a raw-query round-trip format: it percent-decodes names and values,
normalizes ``+`` and ``%20`` to the same space, and cannot retain the distinction
between a name-only token and an explicit empty value.

Working with URLs
~~~~~~~~~~~~~~~~~

Use `urllib.parse.urlsplit <https://docs.python.org/3/library/urllib.parse.html#urllib.parse.urlsplit>`__
to keep URL parsing separate from query-string decoding. Pass the encoded
``query`` component directly to ``qs.decode`` without calling ``unquote``,
``unquote_plus``, ``parse_qs``, or ``parse_qsl`` first:

.. code:: python

   from urllib.parse import urlsplit

   import qs_codec as qs

   parts = urlsplit(
       'https://example.com/search?filter%5Bname%5D=Jane%20Doe&flag#results'
   )
   params = qs.decode(
       parts.query,
       qs.DecodeOptions(strict_null_handling=True),
   )

   assert params == {
       'filter': {'name': 'Jane Doe'},
       'flag': None,
   }

Passing the encoded component unchanged ensures that escaped delimiters such as
``%26``, escaped percent signs such as ``%2525``, and encoded bracket syntax
reach ``qs.decode`` without being decoded twice.

To replace a URL query, encode fresh data and assign it to the split result's
``query`` component:

.. code:: python

   updated = parts._replace(
       query=qs.encode({
           'filter': {'name': 'John Doe'},
           'tags': ['a', 'b'],
       }),
   ).geturl()

   assert updated == (
       'https://example.com/search?'
       'filter%5Bname%5D=John%20Doe&tags%5B0%5D=a&tags%5B1%5D=b'
       '#results'
   )

Keep `EncodeOptions.add_query_prefix <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.add_query_prefix>`__
set to ``False`` (the default) when assigning to ``SplitResult.query``. Options
such as ``encode=False``, ``encode_values_only=True``, or a custom encoder can
emit raw URL-structural characters, so callers using them must ensure the result
is safe query-component text.

This pattern replaces the existing query; it does not append or merge it.
Appending or decoding and re-encoding an arbitrary query can change delimiter,
duplicate-key, name-only, list-format, ordering, and percent-encoding semantics.
``SplitResult.geturl()`` may also normalize URL spelling and removes an explicit
empty ``?`` delimiter.

Decoding
~~~~~~~~

``decode()`` copies containers from pre-tokenized mappings and custom decoder
values before merging or compacting the result. During copying, nested mapping
types such as ``OrderedDict`` and ``defaultdict`` become plain ``dict`` objects,
and list subclasses become plain ``list`` objects. The library retains its own
overflow and conflict markers and preserves shared references and cycles within
the copy. A list or dictionary that the decoder returned for several values is
therefore one object wherever it appears in the result, so a later merge that
writes into it shows in all of those places: with ``a=x&a=S,S`` and
``list_limit=1``, where the decoder returns a dictionary for ``S``, a following
``a[1][new]=z`` adds ``new`` to each of them. A merge that turns a list into a
dictionary affects only the key being merged into, and so does a further value
for the same key (``b=x`` or ``b[]=x``), which is combined into a new list or
dictionary.
The caller's container is never changed.

When a merge would grow a shared list past ``list_limit`` and
``raise_on_limit_exceeded`` is off, only the key being merged into becomes an
overflow ``dict``; other places that hold the list keep it as it was before that
merge (Node ``qs`` leaves them grown):

.. code:: python

   import qs_codec as qs

   items = ['p']
   assert qs.decode(
       {'x': items, 'y': items, '[x]': ['a', 'b']},
       qs.DecodeOptions(list_limit=2),
   ) == {'x': {'0': 'p', '1': 'a', '2': 'b'}, 'y': ['p']}

``decode()`` raises ``ValueError`` when a container occurs in several places and
merging and copying visit too many entries: more than 100,000, or ten times the
size of the input if that is more. A container occurs in several places when a
mapping input holds it more than once, or a custom decoder returns one object for
several values. In such a decode every merge counts, as do the copies
for ``[]`` keys and for the further values of a key, and scans of a list for
``list_limit``. The size of the input is the length of its top-level keys, the
entries of each container in it or returned by the decoder, counted once, and the
elements of comma-separated values. The limit applies whatever
``raise_on_limit_exceeded`` says. Nothing is refused when every container occurs
once, so a query string decoded with the default decoder is not affected, and
neither is a custom decoder whose containers, and what they hold, are new for
every value.

dictionaries
^^^^^^^^^^^^

`decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ allows you to create nested ``dict``\ s within your query
strings, by surrounding the name of sub-keys with square brackets
``[]``. For example, the string ``'foo[bar]=baz'`` converts to:

.. code:: python

   import qs_codec as qs

   assert qs.decode('foo[bar]=baz') == {'foo': {'bar': 'baz'}}

URI encoded strings work too:

.. code:: python

   import qs_codec as qs

   assert qs.decode('a%5Bb%5D=c') == {'a': {'b': 'c'}}

You can also nest your ``dict``\ s, like ``'foo[bar][baz]=foobarbaz'``:

.. code:: python

   import qs_codec as qs

   assert qs.decode('foo[bar][baz]=foobarbaz') == {'foo': {'bar': {'baz': 'foobarbaz'}}}

By default, when nesting ``dict``\ s qs will only decode up to 5
children deep. This means if you attempt to decode a string like
``'a[b][c][d][e][f][g][h][i]=j'`` your resulting ``dict`` will be:

.. code:: python

   import qs_codec as qs

   assert qs.decode("a[b][c][d][e][f][g][h][i]=j") == {
       "a": {"b": {"c": {"d": {"e": {"f": {"[g][h][i]": "j"}}}}}}
   }

This depth can be overridden by setting the `depth <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.depth>`_:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a[b][c][d][e][f][g][h][i]=j',
       qs.DecodeOptions(depth=1),
   ) == {'a': {'b': {'[c][d][e][f][g][h][i]': 'j'}}}

Setting ``depth=0`` stops bracket notation from creating nested keys. The
usual key decoding and normalization still run, so ``a%5Bb%5D`` becomes the
flat key ``a[b]``. A single outer bracket pair is still stripped, so ``[a]=b``
decodes to ``{'a': 'b'}``, while ``[a]b=foo`` and ``[abc=v`` stay literal.

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[b]=c&a%5Bd%5D=e', qs.DecodeOptions(depth=0)) == {
       'a[b]': 'c',
       'a[d]': 'e',
   }
   assert qs.decode('[a]=b&[a]b=foo', qs.DecodeOptions(depth=0)) == {
       'a': 'b',
       '[a]b': 'foo',
   }

You can configure `decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ to throw an error
when parsing nested input beyond this depth using `strict_depth <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.strict_depth>`__ (defaults to ``False``):

.. code:: python

   import qs_codec as qs

   try:
       qs.decode(
           'a[b][c][d][e][f][g][h][i]=j',
           qs.DecodeOptions(depth=1, strict_depth=True),
       )
   except IndexError as e:
       assert str(e) == 'Input depth exceeded depth option of 1 and strict_depth is True'

The depth limit helps mitigate abuse when `decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ is used to parse user
input, and it is recommended to keep it a reasonably small number. `strict_depth <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.strict_depth>`__
adds a layer of protection by throwing an ``IndexError`` when the limit is exceeded, allowing you to catch and handle such cases.

For similar reasons, by default `decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ will only parse up to 1000 parameters. This can be overridden by passing a
`parameter_limit <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.parameter_limit>`__ option:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a=b&c=d',
       qs.DecodeOptions(parameter_limit=1),
   ) == {'a': 'b'}

To bypass the leading question mark, use `ignore_query_prefix <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.ignore_query_prefix>`__:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       '?a=b&c=d',
       qs.DecodeOptions(ignore_query_prefix=True),
   ) == {'a': 'b', 'c': 'd'}

An optional `delimiter <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.delimiter>`__ can also be passed:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a=b;c=d',
       qs.DecodeOptions(delimiter=';'),
   ) == {'a': 'b', 'c': 'd'}

`delimiter <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.delimiter>`__ can be a regular expression too:

.. code:: python

   import qs_codec as qs
   import re

   assert qs.decode(
       'a=b;c=d',
       qs.DecodeOptions(delimiter=re.compile(r'[;,]')),
   ) == {'a': 'b', 'c': 'd'}

Option `allow_dots <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.allow_dots>`__
can be used to enable dot notation:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a.b=c',
       qs.DecodeOptions(allow_dots=True),
   ) == {'a': {'b': 'c'}}

Option `decode_dot_in_keys <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.decode_dot_in_keys>`__
can be used to decode dots in keys.

**Note:** it implies `allow_dots <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.allow_dots>`__, so
`decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ will error if you set `decode_dot_in_keys <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.decode_dot_in_keys>`__
to ``True``, and `allow_dots <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.allow_dots>`__ to ``False``.

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'name%252Eobj.first=John&name%252Eobj.last=Doe',
       qs.DecodeOptions(decode_dot_in_keys=True),
   ) == {'name.obj': {'first': 'John', 'last': 'Doe'}}

Option `allow_empty_lists <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.allow_empty_lists>`__ can
be used to allowing empty ``list`` values in a ``dict``

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'foo[]&bar=baz',
       qs.DecodeOptions(allow_empty_lists=True),
   ) == {'foo': [], 'bar': 'baz'}

Option `duplicates <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.duplicates>`__ can be used to
change the behavior when duplicate keys are encountered

.. code:: python

   import qs_codec as qs

   assert qs.decode('foo=bar&foo=baz') == {'foo': ['bar', 'baz']}

   assert qs.decode(
       'foo=bar&foo=baz',
       qs.DecodeOptions(duplicates=qs.Duplicates.COMBINE),
   ) == {'foo': ['bar', 'baz']}

   assert qs.decode(
       'foo=bar&foo=baz',
       qs.DecodeOptions(duplicates=qs.Duplicates.FIRST),
   ) == {'foo': 'bar'}

   assert qs.decode(
       'foo=bar&foo=baz',
       qs.DecodeOptions(duplicates=qs.Duplicates.LAST),
   ) == {'foo': 'baz'}

If you have to deal with legacy browsers or services, there’s also
support for decoding percent-encoded octets as `LATIN1 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.charset.Charset.LATIN1>`__:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a=%A7',
       qs.DecodeOptions(charset=qs.Charset.LATIN1),
   ) == {'a': '§'}

Some services add an initial ``utf8=✓`` value to forms so that old
Internet Explorer versions are more likely to submit the form as utf-8.
Additionally, the server can check the value against wrong encodings of
the checkmark character and detect that a query string or
``application/x-www-form-urlencoded`` body was *not* sent as ``utf-8``,
e.g. if the form had an ``accept-charset`` parameter or the containing
page had a different character set.

`decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ supports this mechanism via the
`charset_sentinel <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.charset_sentinel>`__ option.
If specified, the ``utf8`` parameter will be omitted from the returned
``dict``. It will be used to switch to `LATIN1 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.charset.Charset.LATIN1>`__ or
`UTF8 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.charset.Charset.UTF8>`__ mode depending on how the checkmark is encoded.

**Important**: When you specify both the `charset <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.charset>`__
option and the `charset_sentinel <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.charset_sentinel>`__ option, the
`charset <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.charset>`__ will be overridden when the request contains a
``utf8`` parameter from which the actual charset can be deduced. In that
sense the `charset <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.charset>`__ will behave as the default charset
rather than the authoritative charset.

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'utf8=%E2%9C%93&a=%C3%B8',
       qs.DecodeOptions(
           charset=qs.Charset.LATIN1,
           charset_sentinel=True,
       ),
   ) == {'a': 'ø'}

   assert qs.decode(
       'utf8=%26%2310003%3B&a=%F8',
       qs.DecodeOptions(
           charset=qs.Charset.UTF8,
           charset_sentinel=True,
       ),
   ) == {'a': 'ø'}

If you want to decode the `&#...; <https://www.w3schools.com/html/html_entities.asp>`__ syntax to the actual character, you can specify the
`interpret_numeric_entities <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.interpret_numeric_entities>`__
option as well:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a=%26%239786%3B',
       qs.DecodeOptions(
           charset=qs.Charset.LATIN1,
           interpret_numeric_entities=True,
       ),
   ) == {'a': '☺'}

It also works when the charset has been detected in
`charset_sentinel <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.charset_sentinel>`__ mode.

lists
^^^^^

`decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ can also decode ``list``\ s using a similar ``[]`` notation:

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[]=b&a[]=c') == {'a': ['b', 'c']}

You may specify an index as well:

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[1]=c&a[0]=b') == {'a': ['b', 'c']}

Note that the only difference between an index in a ``list`` and a key
in a ``dict`` is that the value between the brackets must be a number to
create a ``list``. When creating ``list``\ s with specific indices,
`decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ will compact a sparse ``list`` to
only the existing values preserving their order:

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[1]=b&a[15]=c') == {'a': ['b', 'c']}

Note that an empty ``str``\ing is also a value, and will be preserved:

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[]=&a[]=b') == {'a': ['', 'b']}

   assert qs.decode('a[0]=b&a[1]=&a[2]=c') == {'a': ['b', '', 'c']}

`decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ also limits each ``list`` to a
maximum element count of ``20``. Index ``19`` is the last index that can create
a default ``list``; index ``20`` and higher are converted to a ``dict`` with
the index as the key. This prevents inputs such as ``a[999999999]`` from
creating massive sparse lists.

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[100]=b') == {'a': {'100': 'b'}}

This limit can be overridden by passing a `list_limit <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.list_limit>`__
option:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a[1]=b',
       qs.DecodeOptions(list_limit=0),
   ) == {'a': {'1': 'b'}}

The same limit is enforced cumulatively when duplicate keys, mixed list
notation, or comma-separated values grow a list. A result exactly at the limit
remains a ``list``. Above the limit, decoding uses a numeric-keyed ``dict`` by
default, or raises ``ValueError`` when ``raise_on_limit_exceeded=True``.

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a=x&a=y',
       qs.DecodeOptions(list_limit=1),
   ) == {'a': {'0': 'x', '1': 'y'}}

With ``comma=True``, raw query-string comma values on non-``[]=`` keys (both
flat ``a=1,2,3,4`` and nested ``a[b]=1,2,3,4``) promote to numeric-keyed
mappings above ``list_limit`` when ``raise_on_limit_exceeded=False`` (whereas on
pre-tokenized ``Mapping`` inputs, ``qs.decode({'a': '1,2,3,4'}, DecodeOptions(comma=True, list_limit=3))``
converts to ``{'a': {'0': '1', '1': '2', '2': '3', '3': '4'}}`` the same way, matching
Node.js ``qs``; ``raise_on_limit_exceeded=True`` raises ``ValueError`` in both modes). A value
assigned through ``[]=`` counts as one outer list element, so
``a[]=b,c&a[]=d`` decodes to ``{'a': [['b', 'c'], 'd']}``, whereas flat
``a=b,c&a=d`` decodes to ``{'a': ['b', 'c', 'd']}``. Without raising, an
inner comma-separated group assigned through ``[]=`` may exceed ``list_limit``
and stays nested; with ``raise_on_limit_exceeded=True``, each oversized inner
group raises too. ``list_limit`` applies independently to the lists the decoder
builds or grows. Lists already present in mapping input are not recursively
checked. Scalars and explicitly allowed empty lists (``a[]=`` with
``allow_empty_lists=True``) remain accepted even when ``list_limit <= 0``.
A numeric-keyed overflow mapping stands for a list past the limit, so whatever
joins it is added to it as list elements: a later value (``a[]=x``), a later
comma group (``a=x&a=y,z``), and an oversized comma group appended to another
one all spread into numeric keys of the same mapping. They usually go after its
highest index, but, as in Node ``qs``, they can first fill positions left vacant
below it (``a[5]=x&a[]=y&a[]=z`` with ``list_limit=3`` is
``{'a': {'5': 'x', '0': 'y', '1': 'z'}}``). An index
written past the limit (``a[21]=x``) stays the key it was given, whether a
plain value comes before it (``a=y&a[21]=x`` is ``{'a': {'0': 'y', '21': 'x'}}``)
or after it. Empty strings, ``0``, ``False`` and ``None`` are values like any
other when they meet an existing value, so ``m[a]=1&m=`` decodes to
``{'m': [{'a': '1'}, '']}``. Bracketed comma groups in raw query strings remain one nested
value apiece (whereas on pre-tokenized ``Mapping`` inputs, ``qs.decode({'a[]': 'b,c'}, DecodeOptions(comma=True))``
returns ``{'a': ['b', 'c']}``, matching Node.js ``qs``).

An overflow mapping from an earlier result can come back through a custom decoder or a mapping input. With
``raise_on_limit_exceeded=True``, combining it with a list or a single value under the same key raises ``ValueError``
if an item would be added at or moved to index ``list_limit`` or higher, or if a prepend merge checks a resulting
highest destination index at or above ``list_limit`` (even when an existing index above ``0`` did not shift).
On its own it is kept. Node ``qs`` 6.17.2 differs: if its decoder returns such a value for ``B``, ``a=x&a=B`` succeeds
at any limit and ``a=B&a=x`` fails at any limit.

To disable ``list`` parsing entirely, set `parse_lists <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.parse_lists>`__
to ``False``.

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a[]=b',
       qs.DecodeOptions(parse_lists=False),
   ) == {'a': {'0': 'b'}}

If you mix notations, `decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ will merge the two items into a ``dict``:

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[0]=b&a[b]=c') == {'a': {'0': 'b', 'b': 'c'}}

You can also create ``list``\ s of ``dict``\ s:

.. code:: python

   import qs_codec as qs

   assert qs.decode('a[][b]=c') == {'a': [{'b': 'c'}]}

(`decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__ *cannot convert nested ``dict``\ s, such as ``'a={b:1},{c:d}'``*)

primitive values (``int``, ``bool``, ``None``, etc.)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

By default, all values are parsed as ``str``\ings.

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a=15&b=true&c=null',
   ) == {'a': '15', 'b': 'true', 'c': 'null'}

Encoding
~~~~~~~~

The default encoder writes ``str``, ``bytes``, ``int``, ``float``, ``bool``, ``Decimal``, ``Enum`` and ``datetime``
values as text. Mappings, lists and tuples are walked. Any other value is written as its ``str()`` if its class defines
a ``__str__`` of its own, as ``date``, ``UUID`` and path classes do, and as empty otherwise, as a ``set``, a generator
or a plain object is; a ``bytearray`` is empty too. ``encode=False`` writes ``str()`` of each of them. ``date`` and
``time`` values do not go through ``serialize_date``, which only takes a ``datetime``. Convert a numpy array with
``.tolist()``, or it is written as ``[1 2]``.

A key that is not a ``str`` is written as text, at the top level as below it: ``{None: 'a', True: 'b', 2.0: 'c'}`` is
``None=a&True=b&2=c``, where Node ``qs`` writes ``null`` and ``true``. An ``int`` or ``float`` key is written as that
value is (``2.0`` is ``2``). Other keys are written with ``str()``, so a ``bytes`` key is ``b'…'``: decode it first.

The default encoder reads ``bytes`` values as UTF-8, whichever ``charset`` is
selected, and raises ``UnicodeDecodeError`` for bytes that are not valid UTF-8
(Node ``qs`` writes ``U+FFFD`` instead). Decode them yourself, for example with
``errors='replace'``, if they may be malformed.

When encoding, `encode <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.encode>`__ by default URI encodes output. ``dict``\ s are
encoded as you would expect:

.. code:: python

   import qs_codec as qs

   assert qs.encode({'a': 'b'}) == 'a=b'
   assert qs.encode({'a': {'b': 'c'}}) == 'a%5Bb%5D=c'

This encoding can be disabled by setting the `encode <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encode>`__
option to ``False``:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': {'b': 'c'}},
       qs.EncodeOptions(encode=False),
   ) == 'a[b]=c'

Encoding can be disabled for keys by setting the
`encode_values_only <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encode_values_only>`__ option to ``True``:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {
           'a': 'b',
           'c': ['d', 'e=f'],
           'f': [
               ['g'],
               ['h']
           ]
       },
       qs.EncodeOptions(encode_values_only=True)
   ) == 'a=b&c[0]=d&c[1]=e%3Df&f[0][0]=g&f[1][0]=h'

Maximum encoding depth
^^^^^^^^^^^^^^^^^^^^^^

You can cap how deep the encoder will traverse by setting the
`max_depth <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.max_depth>`__
option. If unset, traversal is unbounded by this option. When set, the provided limit is enforced directly.
Lists and tuples nested inside a ``ListFormat.COMMA`` list are prepared and joined into one comma-formatted value and
are not counted toward ``max_depth``.

.. code:: python

   import qs_codec as qs

   try:
       qs.encode({'a': {'b': {'c': 'd'}}}, qs.EncodeOptions(max_depth=2))
   except ValueError as e:
       assert str(e) == 'Maximum encoding depth exceeded'

``max_depth=0`` permits root scalar values but rejects any nested child:

.. code:: python

   assert qs.encode({'a': 'b'}, qs.EncodeOptions(max_depth=0)) == 'a=b'


This encoding can also be replaced by a custom ``Callable`` in the
`encoder <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encoder>`__ option:

.. code:: python

   import qs_codec as qs
   import typing as t


   def custom_encoder(
       value: str,
       charset: t.Optional[qs.Charset],
       format: t.Optional[qs.Format],
   ) -> str:
       if value == 'č':
           return 'c'
       return value


   assert qs.encode(
       {'a': {'b': 'č'}},
       qs.EncodeOptions(encoder=custom_encoder),
   ) == 'a[b]=c'

(Note: the `encoder <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encoder>`__ option does not apply if
`encode <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encode>`__ is ``False``).

Similar to `encoder <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encoder>`__ there is a
`decoder <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.decoder>`__ option for `decode <https://techouse.github.io/qs_codec/qs_codec.html#module-qs_codec.decode>`__
to override decoding of properties and values:

.. code:: python

   import qs_codec as qs
   import typing as t

   def custom_decoder(
       value: t.Any,
       charset: t.Optional[qs.Charset],
   ) -> t.Union[int, str]:
       try:
           return int(value)
       except ValueError:
           return value

   assert qs.decode(
       'foo=123',
       qs.DecodeOptions(decoder=custom_decoder),
   ) == {'foo': 123}

Examples beyond this point will be shown as though the output is not URI
encoded for clarity. Please note that the return values in these cases
*will* be URI encoded during real usage.

When ``list``\s are encoded, they follow the
`list_format <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.list_format>`__ option, which defaults to
`INDICES <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.list_format.ListFormat.INDICES>`__:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': ['b', 'c', 'd']},
       qs.EncodeOptions(encode=False)
   ) == 'a[0]=b&a[1]=c&a[2]=d'

You may override this by setting the `indices <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.indices>`__ option to
``False``, or to be more explicit, the `list_format <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.list_format>`__
option to `REPEAT <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.list_format.ListFormat.REPEAT>`__:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': ['b', 'c', 'd']},
       qs.EncodeOptions(
           encode=False,
           indices=False,
       ),
   ) == 'a=b&a=c&a=d'

You may use the `list_format <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.list_format>`__ option to specify the
format of the output ``list``:

.. code:: python

   import qs_codec as qs

   # ListFormat.INDICES
   assert qs.encode(
       {'a': ['b', 'c']},
       qs.EncodeOptions(
           encode=False,
           list_format=qs.ListFormat.INDICES,
       ),
   ) == 'a[0]=b&a[1]=c'

   # ListFormat.BRACKETS
   assert qs.encode(
       {'a': ['b', 'c']},
       qs.EncodeOptions(
           encode=False,
           list_format=qs.ListFormat.BRACKETS,
       ),
   ) == 'a[]=b&a[]=c'

   # ListFormat.REPEAT
   assert qs.encode(
       {'a': ['b', 'c']},
       qs.EncodeOptions(
           encode=False,
           list_format=qs.ListFormat.REPEAT,
       ),
   ) == 'a=b&a=c'

   # ListFormat.COMMA
   assert qs.encode(
       {'a': ['b', 'c']},
       qs.EncodeOptions(
           encode=False,
           list_format=qs.ListFormat.COMMA,
       ),
   ) == 'a=b,c'

**Note:** When using `list_format <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.list_format>`__ set to
`COMMA <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.list_format.ListFormat.COMMA>`_, you can also pass the
`comma_round_trip <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.comma_round_trip>`__ option set to ``True`` or
``False``, to append ``[]`` on single-item ``list``\ s, so that they can round trip through a decoding.
Set the `comma_compact_nulls <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.comma_compact_nulls>`__ option to ``True`` with the same
format when you'd like to drop ``None`` entries instead of keeping empty slots (e.g. ``[True, False, None, True]`` becomes
``true,false,true``).

With ``COMMA``, each item is encoded on its own and the separator between items is a literal ``,``
(``{'a': ['b,c', 'd']}`` becomes ``a=b%2Cc,d``), so a comma inside an item is still written as ``%2C``. A ``list`` nested in
a comma list is joined into one item first, with its own commas written as ``%2C``. A list holding a single ``''`` writes ``a=`` (``['', '']`` writes ``a=,``)
(it is not treated as ``None``). Decode such a query string with ``DecodeOptions(comma=True)``.
In a comma list, dates directly in the list are serialized before dates in nested lists. Node ``qs`` serializes in list
order.

Only a ``list`` or a ``tuple`` is treated as a list. A ``set``, a generator or a ``range``, for example, is not joined:
the default encoder writes it as an empty item, and ``encode=False`` writes its ``str()``. Dates in it are not passed to
``serialize_date``. The same holds when it is the value of a key (``{'a': {1, 2}}`` is ``a=``).

`BRACKETS <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.list_format.ListFormat.BRACKETS>`__ notation is used for encoding ``dict``\s by default:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': {'b': {'c': 'd', 'e': 'f'}}},
       qs.EncodeOptions(encode=False),
   ) == 'a[b][c]=d&a[b][e]=f'

You may override this to use dot notation by setting the
`allow_dots <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.allow_dots>`__ option to ``True``:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': {'b': {'c': 'd', 'e': 'f'}}},
       qs.EncodeOptions(encode=False, allow_dots=True),
   ) == 'a.b.c=d&a.b.e=f'

You may encode dots in keys of ``dict``\s by setting
`encode_dot_in_keys <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encode_dot_in_keys>`__ to ``True``:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'name.obj': {'first': 'John', 'last': 'Doe'}},
       qs.EncodeOptions(
           allow_dots=True,
           encode_dot_in_keys=True,
       ),
   ) == 'name%252Eobj.first=John&name%252Eobj.last=Doe'

   assert qs.encode(
       {'a.b': 'x'},
       qs.EncodeOptions(allow_dots=True, encode_dot_in_keys=True),
   ) == 'a%252Eb=x'

**Caveat:** When both `encode_values_only <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encode_values_only>`__
and `encode_dot_in_keys <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.encode_dot_in_keys>`__ are set to
``True``, only dots in keys and nothing else will be encoded!

You may allow empty ``list`` values by setting the
`allow_empty_lists <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.allow_empty_lists>`__ option to ``True``:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'foo': [], 'bar': 'baz', },
       qs.EncodeOptions(
           encode=False,
           allow_empty_lists=True,
       ),
   ) == 'foo[]&bar=baz'

Empty ``str``\ings and ``None`` values will be omitted, but the equals sign (``=``) remains in place:

.. code:: python

   import qs_codec as qs

   assert qs.encode({'a': ''}) == 'a='

Keys with no values (such as an empty ``dict`` or ``list``) will return nothing:

.. code:: python

   import qs_codec as qs

   assert qs.encode({'a': []}) == ''

   assert qs.encode({'a': {}}) == ''

   assert qs.encode({'a': [{}]}) == ''

   assert qs.encode({'a': {'b': []}}) == ''

   assert qs.encode({'a': {'b': {}}}) == ''

The query string may optionally be prepended with a question mark (``?``) by setting
`add_query_prefix <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.add_query_prefix>`__ to ``True``:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': 'b', 'c': 'd'},
       qs.EncodeOptions(add_query_prefix=True),
   ) == '?a=b&c=d'

The `delimiter <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.delimiter>`__ may be overridden as well:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': 'b', 'c': 'd', },
       qs.EncodeOptions(delimiter=';')
   ) == 'a=b;c=d'

``float`` values are written like JavaScript ``String(x)``: the shortest digits that round-trip, plain notation when
``1e-6 <= |x| < 1e21``, otherwise a lower-case exponent with a sign, and no trailing ``.0``. ``nan``, ``inf`` and
``-0.0`` become ``NaN``, ``Infinity`` and ``0``. ``int`` and ``Decimal`` values use ``str()``. An ``Enum`` member
that is itself a number (``IntEnum``, ``IntFlag``, or a ``float``/``int`` mix-in) is written as that number on every
Python version, unless its class defines ``__str__``. A ``str`` mix-in member (``class Letter(str, Enum)``) is
already a string, so the default encoder writes its value (``a``), while ``encode=False`` writes ``str()``
(``Letter.A``); other ``Enum`` members use ``str()``.

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': 1e20, 'b': 1e21, 'c': 1e-7, 'd': 2.0},
       qs.EncodeOptions(encode=False)
   ) == 'a=100000000000000000000&b=1e+21&c=1e-7&d=2'

If you only want to override the serialization of `datetime <https://docs.python.org/3/library/datetime.html#datetime-objects>`__
objects, you can provide a ``Callable`` in the
`serialize_date <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.serialize_date>`__ option:

.. code:: python

   import qs_codec as qs
   import datetime
   import sys

   # First case: encoding a datetime object to an ISO 8601 string
   assert (
       qs.encode(
           {
               "a": (
                   datetime.datetime.fromtimestamp(7, datetime.UTC)
                   if sys.version_info.major == 3 and sys.version_info.minor >= 11
                   else datetime.datetime.utcfromtimestamp(7)
               )
           },
           qs.EncodeOptions(encode=False),
       )
       == "a=1970-01-01T00:00:07+00:00"
       if sys.version_info.major == 3 and sys.version_info.minor >= 11
       else "a=1970-01-01T00:00:07"
   )

   # Second case: encoding a datetime object to a timestamp string
   assert (
       qs.encode(
           {
               "a": (
                   datetime.datetime.fromtimestamp(7, datetime.UTC)
                   if sys.version_info.major == 3 and sys.version_info.minor >= 11
                   else datetime.datetime.utcfromtimestamp(7)
               )
           },
           qs.EncodeOptions(encode=False, serialize_date=lambda date: str(int(date.timestamp()))),
       )
       == "a=7"
   )

The callable ``filter`` runs before date serialization. A date retained or
returned by the filter still passes through ``serialize_date``.
Neither ``serialize_date`` nor a custom ``encoder`` should change the value being encoded.


To affect the order of parameter keys, you can set a ``Callable`` in the
`sort <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.sort>`__ option:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': 'c', 'z': 'y', 'b': 'f'},
       qs.EncodeOptions(
           encode=False,
           sort=lambda a, b: (a > b) - (a < b)
       )
   ) == 'a=c&b=f&z=y'

Finally, you can use the `filter <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.filter>`__ option to restrict
which keys will be included in the encoded output. If you pass a ``Callable``, it will be called for each key to obtain
the replacement value. Otherwise, if you pass a ``list``, it will be used to select properties and ``list`` indices to
be encoded. An entry selects the key that is equal to it, so ``1`` selects the key ``1`` and not ``'1'`` (Node ``qs``
selects both). A ``list`` item is selected by its ``int`` index; in a ``list`` passed to ``encode`` itself, the index as
a ``str`` selects it too.

.. code:: python

   import qs_codec as qs
   import datetime
   import sys

   # First case: using a Callable as filter
   assert (
       qs.encode(
           {
               "a": "b",
               "c": "d",
               "e": {
                   "f": (
                       datetime.datetime.fromtimestamp(123, datetime.UTC)
                       if sys.version_info.major == 3 and sys.version_info.minor >= 11
                       else datetime.datetime.utcfromtimestamp(123)
                   ),
                   "g": [2],
               },
           },
           qs.EncodeOptions(
               encode=False,
               filter=lambda prefix, value: {
                   "b": None,
                   "e[f]": int(value.timestamp()) if isinstance(value, datetime.datetime) else value,
                   "e[g][0]": value * 2 if isinstance(value, int) else value,
               }.get(prefix, value),
           ),
       )
       == "a=b&c=d&e[f]=123&e[g][0]=4"
   )

   # Second case: using a list as filter
   assert qs.encode(
       {'a': 'b', 'c': 'd', 'e': 'f'},
       qs.EncodeOptions(
           encode=False,
           filter=['a', 'e']
       )
   ) == 'a=b&e=f'

   # Third case: using a list as filter with indices
   assert qs.encode(
       {
           'a': ['b', 'c', 'd'],
           'e': 'f',
       },
       qs.EncodeOptions(
           encode=False,
           filter=['a', 0, 2]
       )
   ) == 'a[0]=b&a[2]=d'

Handling ``None`` values
~~~~~~~~~~~~~~~~~~~~~~~~~~~

By default, ``None`` values are treated like empty ``str``\ings:

.. code:: python

   import qs_codec as qs

   assert qs.encode({'a': None, 'b': ''}) == 'a=&b='

To distinguish between ``None`` values and empty ``str``\s use the
`strict_null_handling <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.strict_null_handling>`__ flag.
In the result string the ``None`` values have no ``=`` sign:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': None, 'b': ''},
       qs.EncodeOptions(strict_null_handling=True),
   ) == 'a&b='

To decode values without ``=`` back to ``None`` use the
`strict_null_handling <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.strict_null_handling>`__ flag:

.. code:: python

   import qs_codec as qs

   assert qs.decode(
       'a&b=',
       qs.DecodeOptions(strict_null_handling=True),
   ) == {'a': None, 'b': ''}

To completely skip rendering keys with ``None`` values, use the
`skip_nulls <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.skip_nulls>`__ flag:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': 'b', 'c': None},
       qs.EncodeOptions(skip_nulls=True),
   ) == 'a=b'

If you’re communicating with legacy systems, you can switch to
`LATIN1 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.charset.Charset.LATIN1>`__ using the
`charset <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.charset>`__ option:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'æ': 'æ'},
       qs.EncodeOptions(charset=qs.Charset.LATIN1)
   ) == '%E6=%E6'

Characters that don’t exist in `LATIN1 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.charset.Charset.LATIN1>`__
will be converted to numeric entities, similar to what browsers do:

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': '☺'},
       qs.EncodeOptions(charset=qs.Charset.LATIN1)
   ) == 'a=%26%239786%3B'

You can use the `charset_sentinel <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.charset_sentinel>`__
option to announce the character by including an ``utf8=✓`` parameter with the proper
encoding of the checkmark, similar to what Ruby on Rails and others do when submitting forms.

.. code:: python

   import qs_codec as qs

   assert qs.encode(
       {'a': '☺'},
       qs.EncodeOptions(charset_sentinel=True)
   ) == 'utf8=%E2%9C%93&a=%E2%98%BA'

   assert qs.encode(
       {'a': 'æ'},
       qs.EncodeOptions(charset=qs.Charset.LATIN1, charset_sentinel=True)
   ) == 'utf8=%26%2310003%3B&a=%E6'

Dealing with special character sets
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

By default, the encoding and decoding of characters is done in
`UTF8 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.charset.Charset.UTF8>`__, and
`LATIN1 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.charset.Charset.LATIN1>`__ support is also built in via
the `charset <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.charset>`__
and `charset <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.decode_options.DecodeOptions.charset>`__ parameter,
respectively.

If you wish to encode query strings to a different character set (i.e.
`Shift JIS <https://en.wikipedia.org/wiki/Shift_JIS>`__)

.. code:: python

   import qs_codec as qs
   import codecs
   import typing as t

   def custom_encoder(
       string: str,
       charset: t.Optional[qs.Charset],
       format: t.Optional[qs.Format],
   ) -> str:
       if string:
           buf: bytes = codecs.encode(string, 'shift_jis')
           result: t.List[str] = ['{:02x}'.format(b) for b in buf]
           return '%' + '%'.join(result)
       return ''

   assert qs.encode(
       {'a': 'こんにちは！'},
       qs.EncodeOptions(encoder=custom_encoder)
   ) == '%61=%82%b1%82%f1%82%c9%82%bf%82%cd%81%49'

This also works for decoding of query strings:

.. code:: python

   import qs_codec as qs
   import re
   import codecs
   import typing as t

   def custom_decoder(
       string: str,
       charset: t.Optional[qs.Charset],
   ) -> t.Optional[str]:
       if string:
           result: t.List[int] = []
           while string:
               match: t.Optional[t.Match[str]] = re.search(r'%([0-9A-F]{2})', string, re.IGNORECASE)
               if match:
                   result.append(int(match.group(1), 16))
                   string = string[match.end():]
               else:
                   break
           buf: bytes = bytes(result)
           return codecs.decode(buf, 'shift_jis')
       return None

   assert qs.decode(
       '%61=%82%b1%82%f1%82%c9%82%bf%82%cd%81%49',
       qs.DecodeOptions(decoder=custom_decoder)
   ) == {'a': 'こんにちは！'}

RFC 3986, RFC 1738, and WHATWG encoding
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The default `format <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.format>`__ is
`RFC3986 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.format.Format.RFC3986>`__ which encodes
``' '`` to ``%20`` which is backward compatible. You can also set the
`format <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.models.encode_options.EncodeOptions.format>`__ to
`RFC1738 <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.format.Format.RFC1738>`__ (encodes ``' '`` to ``+`` and leaves ``(`` / ``)`` unencoded, except with ``Charset.LATIN1``), or
`WHATWG <https://techouse.github.io/qs_codec/qs_codec.models.html#qs_codec.enums.format.Format.WHATWG>`__ (matches WHATWG ``URLSearchParams`` in UTF-8: ``A-Za-z0-9-._*`` unencoded, ``' '`` to ``+``, ``~`` / ``(`` / ``)`` percent-encoded).

.. code:: python

   import qs_codec as qs

   assert qs.encode({'a': 'b c'}) == 'a=b%20c'

   assert qs.encode(
       {'a': 'b c'},
       qs.EncodeOptions(format=qs.Format.RFC3986)
   ) == 'a=b%20c'

   assert qs.encode(
       {'a': 'b c'},
       qs.EncodeOptions(format=qs.Format.RFC1738)
   ) == 'a=b+c'

   assert qs.encode(
       {'a': '~*() '},
       qs.EncodeOptions(format=qs.Format.WHATWG)
   ) == 'a=%7E*%28%29+'

Security & compatibility notes (``qs`` v6.17.2)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- **Parser-differential guidance:** ``decode`` splits each ``key=value`` part on
  a ``]=`` only when a bracket group opens before the first ``=`` (including
  ``%5B`` / ``%5D``) or when the raw input contains a literal ``]=``, matching
  Node ``qs`` v6.17.2. Inputs such as ``a=b[c]=d`` still split at the literal
  ``]=``, whereas percent-encoded brackets after the first ``=`` (such as
  ``q=%5B1%5D=2`` or ``role=guest%5D=admin``) stay in the value.
  Avoid parsing the same query string with both a flat parser (such as a proxy
  or ``urllib.parse.parse_qs``) and ``qs_codec`` for security decisions; keep
  ``parameter_limit``, ``depth`` (with ``strict_depth=True``), and ``list_limit``
  (with ``raise_on_limit_exceeded=True``) bounded on untrusted input.
- **Canonical index upper bound (intentional divergence):** Canonical numeric
  bracket, overflow, and conflict indices are strictly ASCII non-negative
  integers in ``0..=9_007_199_254_740_991`` (``2^53 - 1``). Larger digit strings
  (including ``2^53`` and 4,300+ digit keys) stay ordinary dictionary string
  keys, avoiding IEEE-754 precision-loss overwrites and Python 3.11+ ``int``
  string-digit conversion limits.
- **Numeric entities:**
  ``interpret_numeric_entities=True`` matches ASCII ``&#[0-9]+;`` and, as Node ``qs`` 6.17.2 does,
  decodes Unicode scalar values in ``0..=0x10FFFF`` (including astral code points) and
  combines adjacent UTF-16 surrogate pairs (e.g., ``&#55357;&#56832;`` → ``😀``)
  into a single scalar character. A lone surrogate half (``0xD800..=0xDFFF``) and any value above
  ``0x10FFFF`` become ``U+FFFD``, however many digits it has (parsing is bounded, so a 5,000-digit
  entity is cheap), so decoded strings remain valid UTF-8.
- **Cyclic merge guard:**
  ``Utils.merge`` tracks active container pairs along the current merge path,
  as Node ``qs`` 6.17.2 does (upstream ``ljharb/qs`` commit ``6b64e77``). This
  lets it merge cyclic containers from structured mapping inputs or custom
  decoder values.
- **Python-specific semantics:** ``decode_dot_in_keys=True`` requires
  ``allow_dots=True``; sparse holes are represented internally via ``Undefined``;
  JavaScript prototype-key dropping does not apply to Python dicts; when
  decoding structured mappings whose key ends in ``[]`` with a canonical numeric
  root under ``raise_on_limit_exceeded=True``, the existing ``list``/``tuple``
  size or UTF-16 ``str`` code-unit length at that index counts toward
  ``list_limit`` (independent of ``parse_lists``) without duck-typing dict
  ``"length"`` keys or JS ``Array.prototype`` members; and under
  ``strict_merge=False``, non-string scalar sources merging into an ordinary
  (non-overflow) mapping that are not merge no-ops (merge no-ops are ``None``,
  ``False``, ``0``, ``0.0``, ``NaN``, and ``""``; with the default
  ``strict_merge=True`` they are values to keep, as in Node.js ``qs`` 6.17.2;
  overflow mappings append at the next numeric index) preserve the ``1.x``
  ``[target, source]`` wrapping behavior while enforcing ``list_limit`` and
  ``raise_on_limit_exceeded`` (degrading to ``OverflowDict`` in soft mode or
  raising ``ValueError`` in strict mode).

--------------

Other ports
-----------

+----------------------------+---------------------------------------------------------------+-----------------+
| Port                       | Repository                                                    | Package         |
+============================+===============================================================+=================+
| Dart                       | `techouse/qs <https://github.com/techouse/qs>`__              | |pubdev|        |
+----------------------------+---------------------------------------------------------------+-----------------+
| Kotlin / JVM + Android AAR | `techouse/qs-kotlin <https://github.com/techouse/qs-kotlin>`__| |maven-central| |
+----------------------------+---------------------------------------------------------------+-----------------+
| Swift / Objective-C        | `techouse/qs-swift <https://github.com/techouse/qs-swift>`__  | |spm|           |
+----------------------------+---------------------------------------------------------------+-----------------+
| .NET / C#                  | `techouse/qs-net <https://github.com/techouse/qs-net>`__      | |nuget|         |
+----------------------------+---------------------------------------------------------------+-----------------+
| Rust                       | `techouse/qs_rust <https://github.com/techouse/qs_rust>`__    | |crates.io|     |
+----------------------------+---------------------------------------------------------------+-----------------+
| Node.js (original)         | `ljharb/qs <https://github.com/ljharb/qs>`__                  | |npm|           |
+----------------------------+---------------------------------------------------------------+-----------------+

--------------

Special thanks to the authors of
`qs <https://www.npmjs.com/package/qs>`__ for JavaScript: - `Jordan
Harband <https://github.com/ljharb>`__ - `TJ
Holowaychuk <https://github.com/visionmedia/node-querystring>`__

.. |PyPI - Version| image:: https://img.shields.io/pypi/v/qs_codec?logo=pypi&label=PyPI
   :target: https://pypi.org/project/qs-codec/
   :alt: PyPI version
.. |PyPI - Downloads| image:: https://img.shields.io/pypi/dm/qs_codec?logo=pypi&label=PyPI%20downloads
   :target: https://pypistats.org/packages/qs-codec
   :alt: PyPI downloads
.. |PyPI - Status| image:: https://img.shields.io/pypi/status/qs_codec?logo=pypi
   :target: https://pypi.org/project/qs-codec/
   :alt: PyPI status
.. |PyPI - Python Version| image:: https://img.shields.io/pypi/pyversions/qs_codec?logo=python&label=Python
   :target: https://pypi.org/project/qs-codec/
   :alt: Python version support
.. |PyPy Support| image:: https://img.shields.io/badge/PyPy-3.8%20%7C%203.9%20%7C%203.10%20%7C%203.11%20%7C%203.12-6f42c1?logo=pypy
   :target: https://www.pypy.org/
   :alt: PyPy support status
.. |PyPI - Format| image:: https://img.shields.io/pypi/format/qs_codec?logo=python
   :target: https://pypi.org/project/qs-codec/
   :alt: PyPI format
.. |Test| image:: https://github.com/techouse/qs_codec/actions/workflows/test.yml/badge.svg
   :target: https://github.com/techouse/qs_codec/actions/workflows/test.yml
   :alt: Test Status
.. |CodeQL| image:: https://github.com/techouse/qs_codec/actions/workflows/github-code-scanning/codeql/badge.svg
   :target: https://github.com/techouse/qs_codec/actions/workflows/github-code-scanning/codeql
   :alt: CodeQL Status
.. |Publish| image:: https://github.com/techouse/qs_codec/actions/workflows/publish.yml/badge.svg
   :target: https://github.com/techouse/qs_codec/actions/workflows/publish.yml
   :alt: Publish Status
.. |Docs| image:: https://github.com/techouse/qs_codec/actions/workflows/docs.yml/badge.svg
   :target: https://github.com/techouse/qs_codec/actions/workflows/docs.yml
   :alt: Docs Status
.. |Black| image:: https://img.shields.io/badge/code%20style-black-000000.svg?logo=python
   :target: https://github.com/psf/black
   :alt: Code style Black
.. |codecov| image:: https://codecov.io/gh/techouse/qs_codec/graph/badge.svg?token=Vp0z05yj2l
   :target: https://codecov.io/gh/techouse/qs_codec
   :alt: Code Coverage
.. |Codacy| image:: https://app.codacy.com/project/badge/Grade/7ead208221ae4f6785631043064647e4
   :target: https://app.codacy.com/gh/techouse/qs_codec/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade
   :alt: Codacy Quality
.. |License| image:: https://img.shields.io/github/license/techouse/qs_codec
   :target: LICENSE
   :alt: License
.. |GitHub Sponsors| image:: https://img.shields.io/github/sponsors/techouse?logo=github
   :target: https://github.com/sponsors/techouse
   :alt: GitHub Sponsors
.. |GitHub Repo stars| image:: https://img.shields.io/github/stars/techouse/qs_codec
   :target: https://github.com/techouse/qs_codec/stargazers
   :alt: GitHub Repo stars
.. |Contributor Covenant| image:: https://img.shields.io/badge/Contributor%20Covenant-2.1-4baaaa.svg?logo=contributorcovenant
   :target: CODE-OF-CONDUCT.md
   :alt: Contributor Covenant
.. |OpenSSF| image:: https://www.bestpractices.dev/projects/11863/badge
   :target: https://www.bestpractices.dev/projects/11863
   :alt: OpenSSF Best Practices
.. |flake8| image:: https://img.shields.io/badge/flake8-checked-blueviolet.svg?logo=python
   :target: https://flake8.pycqa.org/en/latest/
   :alt: flake8 Status
.. |mypy| image:: https://img.shields.io/badge/mypy-checked-blue.svg?logo=python
   :target: https://mypy.readthedocs.io/en/stable/
   :alt: typing mypy
.. |pylint| image:: https://img.shields.io/badge/linting-pylint-yellowgreen.svg?logo=python
   :target: https://github.com/pylint-dev/pylint
   :alt: linting pylint
.. |isort| image:: https://img.shields.io/badge/imports-isort-blue.svg?logo=python
   :target: https://pycqa.github.io/isort/
   :alt: imports isort
.. |bandit| image:: https://img.shields.io/badge/security-bandit-blue.svg?logo=python
   :target: https://github.com/PyCQA/bandit
   :alt: Security Status
.. |pubdev| image:: https://img.shields.io/pub/v/qs_dart?logo=dart&label=pub.dev
   :target: https://pub.dev/packages/qs_dart
   :alt: pub.dev version
.. |maven-central| image:: https://img.shields.io/maven-central/v/io.github.techouse/qs-kotlin?logo=kotlin&label=Maven%20Central
   :target: https://central.sonatype.com/artifact/io.github.techouse/qs-kotlin
   :alt: Maven Central version
.. |spm| image:: https://img.shields.io/github/v/release/techouse/qs-swift?logo=swift&label=SwiftPM
   :target: https://swiftpackageindex.com/techouse/qs-swift
   :alt: Swift Package Manager version
.. |nuget| image:: https://img.shields.io/nuget/v/QsNet?logo=dotnet&label=NuGet
   :target: https://www.nuget.org/packages/QsNet
   :alt: NuGet version
.. |crates.io| image:: https://img.shields.io/crates/v/qs_rust?logo=rust&label=crates.io
   :target: https://crates.io/crates/qs_rust
   :alt: crates.io version
.. |npm| image:: https://img.shields.io/npm/v/qs?logo=javascript&label=npm
   :target: https://www.npmjs.com/package/qs
   :alt: npm version
