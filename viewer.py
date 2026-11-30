import argparse
import curses
import re
import sys
import tempfile
import time
from index_uvm import Index, TIME, decode

SOURCE = re.compile(
    rb"^(?:\xef\xbb\xbf)?[ \t]*(?:#[ \t]*)?UVM_(?:INFO|WARNING|ERROR|FATAL)"
    rb"(?P<location>[ \t]+[^\r\n]+?\(\d+\))(?=[ \t]+@)"
)


def message_slice(data, start, end, shift, width, omitted=None):
    """Read a horizontal window in the displayed line, skipping source metadata."""
    if omitted is None:
        return data[min(end, start + shift):min(end, start + shift + width)]
    left, right = omitted
    before = data[min(start + shift, start + left):start + min(left, shift + width)]
    after = start + right + max(0, shift - left)
    return before + data[min(after, end):min(end, after + width - len(before))]


def viewer(win, idx):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    if curses.has_colors():
        curses.start_color()
        curses.init_pair(1, curses.COLOR_CYAN, curses.COLOR_BLACK)
    clock = curses.color_pair(1) | curses.A_BOLD if curses.has_colors() else curses.A_BOLD
    mouse_click = getattr(curses, "BUTTON1_CLICKED", 0)
    wheel_up = getattr(curses, "BUTTON4_PRESSED", 0)
    wheel_down = getattr(curses, "BUTTON5_PRESSED", 0)
    try:
        curses.mousemask(mouse_click | wheel_up | wheel_down)
    except curses.error:
        pass
    expanded, hidden = set(), set()
    items = sorted(range(len(idx.groups)), key=idx.groups.__getitem__)
    manual = set()
    regex_hidden = set()
    pattern = ""
    editing = False
    draft = error = ""
    show_file = True
    listed = items
    panel = False
    choice = shift = offset = 0
    row = 0 if idx.count else None

    def advance(n, pos, step):
        start, _ = idx.entry(n)
        if n in expanded:
            if step > 0:
                end, _ = idx.entry(n + 1)
                nl = idx.data.find(b"\n", pos, end)
                if 0 <= nl < end - 1:
                    return n, nl + 1
            elif pos > start:
                return n, max(start, idx.data.rfind(b"\n", start, pos - 1) + 1)
        nxt = idx.seek_visible(n + step, step, hidden)
        if nxt is None:
            return None
        base, _ = idx.entry(nxt)
        if step < 0 and nxt in expanded:
            end, _ = idx.entry(nxt + 1)
            last = end - int(idx.data[end-1:end] == b"\n")
            base = max(base, idx.data.rfind(b"\n", base, last) + 1)
        return nxt, base

    while True:
        h, w = win.getmaxyx()
        height = max(1, h - 3)
        win.erase()
        folds = {}
        def put(y, x, s, attr=0):
            if y < h and x < w-1:
                try:
                    win.addnstr(y, x, s, w-x-1, attr)
                except curses.error:
                    pass
        file_button = "[F file " + ("on]" if show_file else "off]")
        put(0, 0, "Filters  a all  / regex  Space ID  w/e/! levels  f back" if panel else
            file_button + "  f filters  Enter/click fold  Left/Right scroll  q quit", curses.A_BOLD)
        if panel:
            # Keep the selected filter on screen.
            top = max(0, choice-height+1)
            for y, code in enumerate(listed[top:top+height], 1):
                sev, ident = idx.groups[code]
                put(y, 0, f"[{' ' if code in hidden else 'x'}] {sev:8} {ident}  ({idx.counts[code]:,})",
                    curses.A_REVERSE if y-1+top == choice else 0)
        elif row is not None:
            point = row, offset
            for y in range(1, height+1):
                if point is None:
                    break
                n, pos = point
                start, code = idx.entry(n)
                end, _ = idx.entry(n+1)
                nl = idx.data.find(b"\n", pos, end)
                line_end = end if nl < 0 else nl
                raw = idx.data[pos:min(pos+65536,line_end)] if pos == start else b""
                match = TIME.search(raw.split(b"[",1)[0])
                stamp = decode(match[1]).strip() if match else ""
                width = min(23, max(10, w//5))
                put(y, 0, stamp, clock)
                multi = pos == start and 0 <= nl < end-1
                if multi:
                    folds[y] = n
                mark = ("- " if n in expanded else "+ ") if multi else "  "
                source = SOURCE.match(raw) if not show_file and raw else None
                omitted = source.span("location") if source else None
                part = message_slice(idx.data, pos, line_end, shift, w*4, omitted)
                msg = decode(part).rstrip("\r").expandtabs(4)
                msg = "".join(c if c.isprintable() else "·" for c in msg)
                put(y, width, mark+msg, curses.A_UNDERLINE if y == 1 else 0)
                point = advance(n,pos,1)
        else:
            put(1,0,"No visible records")
        status = f"{idx.count:,} records   {len(hidden)}/{len(items)} groups hidden   horizontal byte {shift}"
        if panel:
            status = f"ID regex: {pattern or '(all)'}   {status}"
        if editing:
            status = "ID regex (Enter apply, Esc cancel): " + draft
            if error:
                put(h-2, 0, error, curses.A_BOLD)
        put(h-1, 0, status)
        win.refresh()
        if editing:
            key = win.get_wch()
            if key in ("\n", "\r", curses.KEY_ENTER):
                try:
                    expression = re.compile(draft)
                except re.error as exc:
                    error = str(exc)
                    continue
                pattern = draft
                regex_hidden = {i for i in items if not expression.search(idx.groups[i][1])}
                listed = [i for i in items if i not in regex_hidden]
                choice = 0
                hidden = manual | regex_hidden
                editing = False
            elif key == "\x1b":
                editing = False
            elif key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                draft = draft[:-1]
            elif key == "\x15":
                draft = ""
            elif isinstance(key, str) and key.isprintable():
                draft += key
            continue
        k = win.getch()
        if k == curses.KEY_MOUSE:
            try:
                _, x, y, _, flags = curses.getmouse()
            except curses.error:
                continue
            if flags & wheel_up:
                k = curses.KEY_UP
            elif flags & wheel_down:
                k = curses.KEY_DOWN
            elif flags & mouse_click and not panel:
                if y in folds:
                    n = folds[y]
                    expanded.symmetric_difference_update([n])
                    if n == row:
                        offset = idx.entry(n)[0]
                elif y == 0 and x < len(file_button):
                    show_file = not show_file
                continue
            else:
                continue
        if not panel and k == ord("F"):
            show_file = not show_file
            continue
        if k == ord("q"):
            break
        if k in (ord("f"),27):
            panel = not panel
            if not panel:
                row = idx.seek_visible(row or 0,1,hidden)
                if row is None:
                    row = idx.seek_visible(idx.count-1,-1,hidden)
                offset = idx.entry(row)[0] if row is not None else 0
            continue
        step = {curses.KEY_DOWN:1,curses.KEY_UP:-1,curses.KEY_NPAGE:height,curses.KEY_PPAGE:-height}.get(k,0)
        if panel:
            choice = max(0,min(len(listed)-1,choice+step))
            if k == ord("/"):
                editing = True
                draft, error = pattern, ""
            elif k == ord("a"):
                if len(manual) == len(items):
                    manual.clear()
                else:
                    manual.update(items)
            elif k in (ord("w"), ord("e"), ord("!")):
                severity = {ord("w"): "WARNING", ord("e"): "ERROR", ord("!"): "FATAL"}[k]
                group = {i for i in items if idx.groups[i][0] == severity}
                if group <= manual:
                    manual.difference_update(group)
                else:
                    manual.update(group)
            elif listed and k == 32:
                manual.symmetric_difference_update([listed[choice]])
            hidden = manual | regex_hidden
        elif k in (curses.KEY_HOME,curses.KEY_END):
            first = k == curses.KEY_HOME
            row = idx.seek_visible(0 if first else idx.count-1,1 if first else -1,hidden)
            if row is not None:
                offset = idx.entry(row)[0]
        elif row is not None:
            if k in (10,13,32,curses.KEY_ENTER):
                expanded.symmetric_difference_update([row])
                offset = idx.entry(row)[0]
            elif k in (curses.KEY_LEFT,curses.KEY_RIGHT):
                shift = max(0, shift + (1 if k == curses.KEY_RIGHT else -1) * max(1, min(32, w - min(23, max(10, w//5)) - 3)))
            for _ in range(abs(step)):
                point = advance(row,offset,1 if step > 0 else -1)
                if point is None:
                    break
                row,offset = point

def main():
    parser = argparse.ArgumentParser(description="Browse a completed UVM simulation log")
    parser.add_argument("log")
    parser.add_argument("--index-dir", help="directory for the temporary binary index")
    args = parser.parse_args()
    last = 0
    def progress(pos,size):
        nonlocal last
        now = time.monotonic()
        if now-last > 0.3:
            print(f"\rIndexing {pos/size:.1%}",file=sys.stderr,end="",flush=True)
            last = now
    with open(args.log,"rb") as source, tempfile.TemporaryFile(dir=args.index_dir) as scratch:
        idx = Index(source,scratch,progress)
        try:
            print("\r",end="",file=sys.stderr)
            curses.wrapper(viewer,idx)
        finally:
            idx.close()

if __name__ == "__main__":
    main()
