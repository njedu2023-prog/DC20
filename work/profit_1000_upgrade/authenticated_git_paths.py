"""Read only selected Git paths, verifying each complete parent tree object.

No recursive-tree inventory, writes, token handling or model authority. The
caller supplies an immutable root tree SHA and its existing authorized reader.
"""
import hashlib
import re


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(value):
    require(type(value) is str and re.fullmatch(r'[0-9a-f]{40}', value), 'EXACT_GIT_SHA_REQUIRED')
    return value


class VerifiedPaths:
    """Point lookups only: this object must never impersonate a complete map."""
    def __init__(self, root_sha, read_tree, *, max_trees=256, max_entries=20000):
        self.root_sha = sha(root_sha)
        self.read_tree = read_tree
        require(type(max_trees) is int and 0 < max_trees <= 256, 'TREE_BUDGET_REQUIRED')
        require(type(max_entries) is int and 0 < max_entries <= 20000, 'ENTRY_BUDGET_REQUIRED')
        self.max_trees, self.max_entries = max_trees, max_entries
        self._cache = {}
        self._reads = 0

    def _tree(self, expected):
        if expected in self._cache:
            return self._cache[expected]
        require(self._reads < self.max_trees, 'PATH_TREE_BUDGET_EXCEEDED')
        self._reads += 1
        document = self.read_tree(expected)
        require(type(document) is dict and document.get('sha') == expected
                and document.get('truncated') is False
                and type(document.get('tree')) is list
                and len(document['tree']) <= self.max_entries, 'COMPLETE_DIRECT_TREE_REQUIRED')
        entries = {}
        modes = {'blob': ('100644', '100755', '120000'), 'tree': ('040000',), 'commit': ('160000',)}
        for item in document['tree']:
            require(type(item) is dict, 'INVALID_TREE_ENTRY')
            name = item.get('path')
            require(type(name) is str and name not in ('', '.', '..')
                    and not any(c in name for c in ('/', '\\', '\0'))
                    and name not in entries, 'INVALID_OR_DUPLICATE_DIRECT_NAME')
            require(item.get('type') in modes and item.get('mode') in modes[item['type']], 'INVALID_TREE_MODE')
            sha(item.get('sha'))
            entries[name] = {k: item[k] for k in ('path', 'mode', 'type', 'sha')}
        ordered = sorted(entries.values(), key=lambda x: (x['path'] + ('/' if x['type'] == 'tree' else '')).encode('utf-8'))
        body = b''.join(x['mode'].lstrip('0').encode() + b' ' + x['path'].encode('utf-8')
                        + b'\0' + bytes.fromhex(x['sha']) for x in ordered)
        actual = hashlib.sha1(b'tree ' + str(len(body)).encode() + b'\0' + body).hexdigest()
        require(actual == expected, 'GIT_TREE_OBJECT_SHA_MISMATCH')
        self._cache[expected] = entries
        return entries

    def get(self, path, default=None):
        require(type(path) is str and path and not any(c in path for c in ('\\', '\0')),
                'EXACT_RELATIVE_PATH_REQUIRED')
        parts = path.split('/')
        require(all(p not in ('', '.', '..') for p in parts), 'EXACT_RELATIVE_PATH_REQUIRED')
        current = self.root_sha
        for index, name in enumerate(parts):
            item = self._tree(current).get(name)
            if item is None:
                return default
            if index == len(parts) - 1:
                return {**item, 'path': path}
            require(item['type'] == 'tree', 'PATH_PARENT_NOT_DIRECTORY')
            current = item['sha']

    def __contains__(self, path):
        return self.get(path) is not None

    def __getitem__(self, path):
        item = self.get(path)
        if item is None:
            raise KeyError(path)
        return item
