/* Buildschmiede Runbook for macOS: the program inside "Buildschmiede Runbook.app".
 *
 * macOS grants accessibility and screen recording to the program that started the Runbook. Started as a plain
 * script that program is the terminal, and the grant covers everything else that runs in it. This launcher runs
 * the Runbook inside the app's own process instead, so that macOS asks for and remembers those permissions under
 * the Runbook's name. It loads the Python the starter chose as a library and hands it the Runbook's script.
 *
 * Built and started by Buildschmiede-Runbook-starten.command:
 *     cc -O2 -o "Buildschmiede Runbook" Buildschmiede-Runbook.c
 *     open "Buildschmiede Runbook.app" --args <Python library> <Python home> <script> [arguments]
 */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 4) {
        /* Opened in the Finder: the app alone does not know where Python and the Runbook are. */
        execl("/usr/bin/osascript", "osascript", "-e",
              "display alert \"Buildschmiede Runbook\" message "
              "\"Bitte mit \\\"Buildschmiede-Runbook-starten.command\\\" starten.\"", (char *) NULL);
        return 64;
    }
    /* A Python loaded as a library finds its own files only if it is told where it lives. */
    setenv("PYTHONHOME", argv[2], 1);
    void *python = dlopen(argv[1], RTLD_NOW | RTLD_GLOBAL);
    int (*run)(int, char **) = python ? (int (*)(int, char **)) dlsym(python, "Py_BytesMain") : NULL;
    if (!run) {
        fprintf(stderr, "Buildschmiede Runbook: %s\n", dlerror());
        return 70;
    }
    /* Python gets this program's name, -B as the starter runs it (no bytecode files), the script and the rest. */
    argv[1] = argv[0];
    argv[2] = "-B";
    int status = run(argc - 1, argv + 1);
    if (status) {
        /* The starter shows what a start that fails wrote here. */
        fprintf(stderr, "Buildschmiede Runbook: ended with status %d\n", status);
    }
    return status;
}
