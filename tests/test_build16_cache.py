#!/usr/bin/env python3
"""Host test of actual patched package selection; not an Android filesystem test."""
import pathlib, subprocess, sys, tempfile
root = pathlib.Path(sys.argv[1])
src = (root / "src/util/disk_cache_os.c").read_text()
start = src.index("   static const char original[]")
end = src.index("   if (lstat(path, &st)", start)
chunk = src[start:end]
# Extract the actual package strings and selection logic; the Android uid,
# /proc read and directory ownership checks remain in production.
declarations = chunk[:chunk.index("   char process")]
selector = chunk[chunk.index("   const char *path = NULL;"):]
assert 'st.st_uid != uid' in src
assert 'uid != geteuid()' in src
assert 'access(path, W_OK | X_OK)' in src
stats = (root / "src/util/disk_cache.c").read_text()
assert '/data/user/0/com.botwrecomp.android.m55.v2/cache/' in stats
test = '''
#include <assert.h>
#include <stddef.h>
#include <string.h>
#include <sys/types.h>
static const char *choose(const char *process, ssize_t n) {
''' + declarations + selector + '''
    return path;
}
int main(void) {
    const char a[] = "com.botwrecomp.android";
    const char b[] = "com.botwrecomp.android.m55.v2";
    const char c[] = "com.botwrecomp.android.m55.v2:worker";
    const char d[] = "com.botwrecomp.android.fake";
    assert(!strcmp(choose(a, sizeof a), "/data/user/0/com.botwrecomp.android/cache"));
    assert(!strcmp(choose(b, sizeof b), "/data/user/0/com.botwrecomp.android.m55.v2/cache"));
    assert(!choose(c, sizeof c));
    assert(!choose(d, sizeof d));
    assert(!choose(b, sizeof b - 1));
    assert(!choose(b, -1));
    char padded[64] = {0};
    memcpy(padded, b, sizeof b);
    assert(!strcmp(choose(padded, sizeof padded), "/data/user/0/com.botwrecomp.android.m55.v2/cache"));
    memcpy(padded + sizeof b, "other", 6);
    assert(!strcmp(choose(padded, sizeof b + 6), "/data/user/0/com.botwrecomp.android.m55.v2/cache"));
    memset(padded, 0, sizeof padded);
    memcpy(padded, a, sizeof a);
    assert(!strcmp(choose(padded, sizeof padded), "/data/user/0/com.botwrecomp.android/cache"));
    assert(!choose(c, sizeof b));
    assert(!choose(b, 0));
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    c = pathlib.Path(tmp) / "test.c"
    exe = pathlib.Path(tmp) / "test"
    c.write_text(test)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print("PASS: exact original/M55 app cache routing, suffix rejection and ownership-check anchors")
