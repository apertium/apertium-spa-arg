#!/usr/bin/env python3
"""Finite lexical consistency test using a trimmed analyser and actual mode stages."""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
from zoneinfo import ZoneInfo
from lxml import etree

TOKEN = re.compile(r'\\.|<[^<>]*>|:')
UNKNOWN = re.compile(r'(?:\^|/)@')
GENERATION_ERROR = re.compile(r'(?<!\\)#(?=\w|<)')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def split_expansion(line):
    for match in TOKEN.finditer(line):
        if match.group() == ':':
            at = match.start()
            sep = line[at:at + 3]
            sep = sep if sep in (':>:', ':<:') else ':'
            return sep, line[at + len(sep):]
    raise ValueError(f'No lt-expand separator: {line!r}')


def escape_key(key):
    result = []
    at = 0
    while at < len(key):
        char = key[at]
        if char == '\\' and at + 1 < len(key):
            result.append(key[at:at + 2])
            at += 2
            continue
        if char in '^$/[]':
            result.append('\\')
        result.append(char)
        at += 1
    return ''.join(result)


def project_source(source, destination):
    """Remove only mandatory enclitic branches, before expensive expansion."""
    tree = etree.parse(str(source))
    removed = 0
    for entry in list(tree.iter('e')):
        mandatory = []
        for child in entry:
            node = child.find('r') if child.tag == 'p' else child if child.tag == 'i' else None
            if node is not None:
                mandatory.extend(tag.get('n') for tag in node.iter('s'))
        if any(mandatory[i:i + 2] == ['prn', 'enc'] for i in range(len(mandatory) - 1)):
            entry.getparent().remove(entry)
            removed += 1
    while True:
        empty = {p.get('n') for p in tree.findall('./pardefs/pardef') if not p.findall('e')}
        dead = [e for e in tree.iter('e') if any(p.get('n') in empty for p in e.findall('par'))]
        if not dead:
            break
        for entry in dead:
            entry.getparent().remove(entry)
            removed += 1
    for paradigm in list(tree.findall('./pardefs/pardef')):
        if not paradigm.findall('e'):
            paradigm.getparent().remove(paradigm)
    tree.write(str(destination), encoding='UTF-8', xml_declaration=True)
    return removed


def frames(path):
    with path.open('rb') as stream:
        pending = b''
        while data := stream.read(1024 * 1024):
            chunks = (pending + data).split(b'\0')
            pending = chunks.pop()
            for chunk in chunks:
                yield chunk.decode('UTF-8')
        if pending.strip():
            raise ValueError(f'Unterminated NUL record in {path}')


def stage(command, source, destination, env):
    with source.open('rb') as inp, destination.open('wb') as out, destination.with_suffix('.stderr').open('wb') as err:
        subprocess.run(command, stdin=inp, stdout=out, stderr=err, env=env, check=True)


def mode_commands(mode):
    parts = [[]]
    for token in shlex.split(mode.read_text()):
        if token == '|':
            parts.append([])
        else:
            parts[-1].append('-g' if token == '$1' else token)
    analyser = next(Path(t) for t in parts[0] if t.endswith('.automorf.bin'))
    start = next(i for i, part in enumerate(parts) if Path(part[0]).name == 'apertium-pretransfer')
    commands = parts[start:]
    if any('$' in token for cmd in commands for token in cmd):
        raise ValueError('Unexpanded shell variables in mode; use a configured or installed mode')
    for cmd in commands:
        cmd.insert(1, '-z')
    if Path(commands[1][0]).name != 'lt-proc' or '-b' not in commands[1]:
        raise ValueError('Expected bilingual lt-proc immediately after pretransfer')
    return analyser, commands


def run_direction(args, direction, source):
    work = args.output / 'tmp' / direction
    work.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop('AP_SETVAR', None)
    mode = args.modes / (direction + '.mode')
    analyser, commands = mode_commands(mode)
    bidix = Path(commands[1][-1])
    trimmed = work / 'trimmed.automorf.bin'
    with (work / 'trim.stdout').open('wb') as out, (work / 'trim.stderr').open('wb') as err:
        subprocess.run(['lt-trim', str(analyser), str(bidix), str(trimmed)], stdout=out, stderr=err, check=True)
    inverse = work / 'trimmed.inverse.bin'
    subprocess.run(['lt-invert', str(trimmed), str(inverse)], check=True)
    projected = work / 'source-no-enclitics.dix'
    removed = project_source(source, projected)
    keys = set()
    expanded = 0
    with (work / 'expand.stderr').open('wb') as err:
        process = subprocess.Popen(['lt-expand', str(projected)], stdout=subprocess.PIPE, stderr=err, text=True)
        try:
            for line in process.stdout:
                expanded += 1
                if 'REGEX' in line or '<prn><enc>' in line:
                    continue
                separator, key = split_expansion(line.rstrip('\n'))
                if separator != ':<:':
                    keys.add(key)
            if process.wait():
                raise RuntimeError(f'lt-expand failed: {work / "expand.stderr"}')
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()
    all_input = work / 'all.input.bin'
    keys = sorted(keys)
    with all_input.open('wb') as out:
        for key in keys:
            out.write(('^' + escape_key(key) + '$ ^.<sent>$\0').encode())
    membership = work / 'membership.bin'
    stage(['lt-proc', '-z', '-g', '-b', str(inverse)], all_input, membership, env)
    selected = []
    records = frames(membership)
    current = work / 'input.bin'
    with current.open('wb') as out:
        for key in keys:
            record = next(records)
            if UNKNOWN.search(record) or record.lstrip().startswith('#'):
                continue
            selected.append(key)
            out.write(('^' + escape_key(key) + '$ ^.<sent>$\0').encode())
    if any(record.strip() for record in records):
        raise ValueError('Extra membership records')
    if not selected:
        raise ValueError('Empty trimmed inventory: refusing to report PASS')
    (work / 'keys.txt').write_text('\n'.join(selected) + '\n')
    bilingual = transfer = generation = None
    stages = []
    for number, command in enumerate(commands, 1):
        name = Path(command[0]).name
        dest = work / f'{number:02d}-{name}.bin'
        stage(command, current, dest, env)
        stages.append(command)
        current = dest
        if name == 'lt-proc' and '-b' in command and '-g' not in command:
            bilingual = dest
        if name == 'apertium-transfer':
            transfer = dest
        if name == 'lt-proc' and '-g' in command:
            generation = dest
    if not all((bilingual, transfer, generation)):
        raise ValueError('Required stages missing from mode')
    streams = [frames(p) for p in (bilingual, transfer, generation, current)]
    totals = dict(total=0, clean=0, missing=0, generation_errors=0)
    by_pos = {}
    with (args.output / f'testvoc-errors.{direction}.jsonl').open('w') as err:
        for key in selected:
            bil, trans, gen, text = [next(stream) for stream in streams]
            pos = re.search(r'<([^>]+)>', key)
            pos = pos[1] if pos else 'NONE'
            counts = by_pos.setdefault(pos, dict.fromkeys(totals, 0))
            missing = bool(UNKNOWN.search(bil))
            failed = bool(UNKNOWN.search(gen) or GENERATION_ERROR.search(text))
            status = 'missing' if missing else 'generation_errors' if failed else 'clean'
            totals['total'] += 1
            totals[status] += 1
            counts['total'] += 1
            counts[status] += 1
            if status != 'clean':
                err.write(json.dumps(dict(source=key, status=status, bilingual=bil, transfer=trans,
                                          generation=gen, output=text), ensure_ascii=False) + '\n')
    if any(record.strip() for stream in streams for record in stream):
        raise ValueError('Extra pipeline records')
    status = 'PASS' if not totals['missing'] and not totals['generation_errors'] else 'FAIL'
    report = dict(direction=direction, status=status, totals=totals, by_pos=by_pos,
                  source=str(source), source_sha256=digest(source), mode=str(mode),
                  mode_sha256=digest(mode), analyser_sha256=digest(analyser),
                  bidix_sha256=digest(bidix), trimmed_sha256=digest(trimmed),
                  expanded_rows=expanded, untrimmed_unique_readings=len(keys),
                  removed_enclitic_branches=removed, commands=stages)
    (args.output / f'testvoc-results.{direction}.json').write_text(json.dumps(report, indent=2) + '\n')
    lines = [f'Testvoc with lt-trim — {direction} — {args.date}',
             f'Status: {status}' + (' — Testvoc OK' if status == 'PASS' else ''),
             'Unique lexical readings accepted by the trimmed source analyser.',
             'Default preferences; complete lexical pipeline from pretransfer.',
             'No bilingual-unknown rows filtered out.', '',
             'POS\tTotal\tClean\tWith @\tWith #\tClean %']
    for pos, counts in sorted(by_pos.items(), key=lambda item: (-item[1]['total'], item[0])):
        lines.append(f"{pos}\t{counts['total']}\t{counts['clean']}\t{counts['missing']}\t{counts['generation_errors']}\t{100 * counts['clean'] / counts['total']:.6f}")
    lines.extend([f"TOTAL\t{totals['total']}\t{totals['clean']}\t{totals['missing']}\t{totals['generation_errors']}\t{100 * totals['clean'] / totals['total']:.6f}", '',
                  'PASS requires zero @ and zero #.',
                  'Scope excludes enclitic combinations, regex-only entries and optional-preference matrix.'])
    (args.output / f'testvoc-summary.{direction}.txt').write_text('\n'.join(lines) + '\n')
    print(direction, status, totals, flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair', required=True, choices=['spa-arg', 'arg-cat'])
    parser.add_argument('--modes', type=Path, help='Directory containing configured/installed .mode files')
    parser.add_argument('--arg-dix', type=Path)
    parser.add_argument('--spa-dix', type=Path)
    parser.add_argument('--cat-dix', type=Path)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--date', default=str(datetime.datetime.now(ZoneInfo('Europe/Madrid')).date()))
    args = parser.parse_args()
    repo = next(parent for parent in Path(__file__).resolve().parents
                if (parent / ('apertium-' + args.pair + '.' + args.pair + '.dix')).is_file())
    args.modes = (args.modes or repo / 'modes').resolve()
    sources = {
        'arg': args.arg_dix or repo.parent / 'apertium-arg/apertium-arg.arg.dix',
        'spa': args.spa_dix or repo.parent / 'apertium-spa/.deps/apertium-spa.spa.dix',
        'cat': args.cat_dix or repo.parent / 'apertium-cat/.deps/apertium-cat.cat.dix',
    }
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    directions = ['spa-arg', 'arg-spa'] if args.pair == 'spa-arg' else ['arg-cat', 'cat-arg']
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(run_direction, args, direction, sources[direction[:3]].resolve()) for direction in directions]
        results = [job.result() for job in jobs]
    return 0 if all(result['status'] == 'PASS' for result in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
