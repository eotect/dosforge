/* cmder.c - DOS command executor with file-based state management
 * 
 * State machine:
 * - IDLE: monitors input.txt for commands
 * - BUSY: executes command, writes output to output.txt
 * - EXIT: cmder shuts down
 * 
 * Files (fixed to startup directory, lowercase, 8.3 compatible):
 * - cmder/state.txt: "idle" or "busy" or "exit"
 * - cmder/input.txt:  command to execute (one line)
 * - cmder/output.txt: command output (stdout)
 * 
 * Usage: cmder [-d dir] [-q] [-n] [-h]
 *   -d dir  Set working directory (default: current directory)
 *   -q      Quiet mode (suppress non-essential output)
 *   -n      Dry run: print commands but don't execute
 *   -h      Show this help
 * 
 * Compile: Turbo C 2.01 small model
 *   tcc -ms -c cmder.c
 *   tlink c0s cmder, cmder.exe,, cs.lib
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dos.h>
#include <process.h>
#include <signal.h>
#include <dir.h>
#include <stdarg.h>

#define STATE_FILE    "cmder\\state.txt"
#define INPUT_FILE    "cmder\\input.txt"
#define OUTPUT_FILE   "cmder\\output.txt"
#define MAX_CMD_LEN   1024
#define MAX_LINE_LEN  256
#define MAX_PATH_LEN  256

/* Global variables - DECLARED ONCE */
volatile int ctrl_c_pressed = 0;
char base_path[MAX_PATH_LEN];
int quiet_mode = 0;
int dry_run = 0;

/* Forward declarations */
void ctrl_c_handler(int sig);
void write_state_reason(const char *state, const char *reason);
int read_line(const char *filename, char *buf, int maxlen);
void clear_file(const char *filename);
void execute_command(const char *cmd);
void send_command(const char *cmd);
void build_path(char *dest, const char *filename);
void print_usage(void);
void log_msg(const char *fmt, ...);
void ensure_cmder_dir(void);

int main(int argc, char *argv[])
{
    char cmd[MAX_CMD_LEN];
    char state[16];
    char prev_state[16] = "";
    int i;

    /* Parse command line arguments */
    for (i = 1; i < argc; i++) {
        if (argv[i][0] == '-' || argv[i][0] == '/') {
            switch (argv[i][1]) {
                case 'd':
                case 'D':
                    if (i + 1 < argc) {
                        i++;
                        if (chdir(argv[i]) != 0) {
                            fprintf(stderr, "Error: Cannot change to directory: %s\n", argv[i]);
                            return 1;
                        }
                    } else {
                        fprintf(stderr, "Error: -d requires a directory argument\n");
                        return 1;
                    }
                    break;
                case 'q':
                case 'Q':
                    quiet_mode = 1;
                    break;
                case 'n':
                case 'N':
                    dry_run = 1;
                    break;
                case 'h':
                case 'H':
                case '?':
                    print_usage();
                    return 0;
                default:
                    fprintf(stderr, "Error: Unknown option: %s\n", argv[i]);
                    print_usage();
                    return 1;
            }
        } else {
            fprintf(stderr, "Error: Unexpected argument: %s\n", argv[i]);
            print_usage();
            return 1;
        }
    }

    /* Get startup directory (absolute path) */
    if (getcwd(base_path, sizeof(base_path)) == NULL) {
        strcpy(base_path, ".\\");
    }
    /* Ensure trailing backslash */
    if (base_path[strlen(base_path) - 1] != '\\') {
        strcat(base_path, "\\");
    }
    log_msg("[START] cmder starting in: %s", base_path);
    if (dry_run) log_msg("[MODE] Dry run enabled (commands will not be executed)");

    /* Ensure cmder subdirectory exists */
    ensure_cmder_dir();

    /* Install Ctrl+C handler */
    signal(SIGINT, ctrl_c_handler);

    /* Initialize state to idle */
    write_state_reason("idle", "startup");
    clear_file(INPUT_FILE);
    clear_file(OUTPUT_FILE);

    /* Main loop */
    while (1) {
        /* Read current state */
        if (!read_line(STATE_FILE, state, sizeof(state))) {
            write_state_reason("idle", "state file missing or unreadable");
            strcpy(state, "idle");
        } else if (strcmp(state, prev_state) != 0) {
            log_msg("[STATE] Current state: %s", state);
            strcpy(prev_state, state);
        }

        if (strcmp(state, "idle") == 0) {
            /* Drain input.txt into the in-memory queue and CLEAR the
             * file at once (user directive); the queue is then executed
             * in full while state = busy. input.txt stays empty during
             * the whole group, so the builder's next write cannot race
             * the queue. */
            static char queue[16][MAX_CMD_LEN];
            int n_cmds = read_all_commands(INPUT_FILE, queue, 16);
            if (n_cmds > 0) {
                int i;
                int exit_requested = 0;
                /* Check for exit command */
                if (strcmp(queue[0], "exit") == 0
                        || strcmp(queue[0], "quit") == 0) {
                    write_state_reason("exit", "exit command received");
                    log_msg("[EXIT] Exit command received: %s", queue[0]);
                    break;
                }
                /* Command group found - switch to busy */
                write_state_reason("busy", "command received");
                clear_file(OUTPUT_FILE);

                for (i = 0; i < n_cmds; i++) {
                    if (strcmp(queue[i], "exit") == 0
                            || strcmp(queue[i], "quit") == 0) {
                        exit_requested = 1;
                        break;  /* stop the group at exit */
                    }
                    if (queue[i][0] == '.') {
                        /* SEND marker: no output redirection */
                        send_command(queue[i] + 1);
                    } else {
                        execute_command(queue[i]);
                    }
                }

                /* Queue FULLY executed - only now change state */
                if (exit_requested) {
                    write_state_reason("exit",
                                       "exit command received");
                    log_msg("[EXIT] Exit command received: %s", queue[i]);
                    break;
                }

                /* Return to idle */
                write_state_reason("idle", "command completed");
            }
        }

        /* Check for Ctrl+C */
        if (ctrl_c_pressed) {
            write_state_reason("exit", "Ctrl+C interrupt");
            log_msg("[EXIT] Interrupted by Ctrl+C");
            break;
        }

        /* Small delay to avoid busy-waiting */
        delay(100);  /* 100ms */
    }

    log_msg("[EXIT] cmder shutting down");
    return 0;
}

/* Ctrl+C handler */
void ctrl_c_handler(int sig)
{
    (void)sig;
    ctrl_c_pressed = 1;
    signal(SIGINT, ctrl_c_handler);
}

/* Build full path: base_path + filename */
void build_path(char *dest, const char *filename)
{
    strcpy(dest, base_path);
    strcat(dest, filename);
}

/* Ensure cmder subdirectory exists - DOS compatible */
void ensure_cmder_dir(void)
{
    char cmder_dir[MAX_PATH_LEN];
    struct ffblk ff;
    strcpy(cmder_dir, base_path);
    strcat(cmder_dir, "cmder");
    if (findfirst(cmder_dir, &ff, FA_DIREC) != 0) {
        mkdir(cmder_dir);
        log_msg("[INIT] Created directory: %s", cmder_dir);
    }
}

/* Print usage/help */
void print_usage(void)
{
    printf("cmder - DOS command executor with file-based state management\n\n");
    printf("Usage: cmder [-d dir] [-q] [-n] [-h]\n\n");
    printf("Options:\n");
    printf("  -d dir   Set working directory (default: current directory)\n");
    printf("  -q       Quiet mode (suppress non-essential output)\n");
    printf("  -n       Dry run: print commands but don't execute\n");
    printf("  -h       Show this help\n\n");
    printf("Files (in cmder/ subdirectory):\n");
    printf("  state.txt   - \"idle\" or \"busy\" or \"exit\"\n");
    printf("  input.txt   - command to execute (one line)\n");
    printf("  output.txt  - command output (stdout)\n\n");
    printf("Commands:\n");
    printf("  Write command to cmder/input.txt, cmder will execute it\n");
    printf("  Write \"exit\" or \"quit\" to cmder/input.txt to stop cmder\n");
    printf("  Press Ctrl+C to stop cmder\n");
}

/* Log message (respects quiet mode) */
void log_msg(const char *fmt, ...)
{
    va_list args;
    if (quiet_mode) return;
    va_start(args, fmt);
    vprintf(fmt, args);
    va_end(args);
    printf("\n");
}

/* Write state to file with logging */
void write_state_reason(const char *state, const char *reason)
{
    char full_path[MAX_PATH_LEN];
    FILE *fp;
    build_path(full_path, STATE_FILE);
    fp = fopen(full_path, "w");
    if (fp) {
        fprintf(fp, "%s", state);
        fclose(fp);
    }
    log_msg("[STATE] Changed to: %s (reason: %s)", state, reason);
}

/* Read the FIRST line and rewrite the file with the REMAINING lines
 * (multi-command queue semantics, user directive): cmder_ctrl execute
 * writes several DOS commands, one per line; each loop pass consumes
 * exactly one command and leaves the rest queued in input.txt */
int read_line_consume(const char *filename, char *buf, int maxlen)
{
    char full_path[MAX_PATH_LEN];
    char rest[MAX_LINE_LEN * 64];
    FILE *fp;
    int len;
    build_path(full_path, filename);
    fp = fopen(full_path, "r");
    if (!fp) return 0;
    rest[0] = '\0';
    if (fgets(buf, maxlen, fp)) {
        /* rest = everything after the first line */
        {
            size_t pos = 0;
            int c;
            while ((c = fgetc(fp)) != EOF && pos < sizeof(rest) - 1) {
                rest[pos++] = (char)c;
            }
            rest[pos] = '\0';
        }
        len = strlen(buf);
        while (len > 0 && (buf[len-1] == '\n' || buf[len-1] == '\r')) {
            buf[--len] = '\0';
        }
        fclose(fp);
        /* queue the remaining lines back (only when non-empty) */
        if (rest[0] != '\0') {
            FILE *w = fopen(full_path, "w");
            if (w) {
                fputs(rest, w);
                fclose(w);
            }
        }
        if (strcmp(filename, INPUT_FILE) == 0 && strlen(buf) > 0) {
            log_msg("[INPUT] Read command: %s", buf);
        }
        return 1;
    }
    fclose(fp);
    return 0;
}

/* Read ALL lines into an in-memory queue, then CLEAR the file at once
 * (user directive): the queue is detached from input.txt immediately so
 * the builder may write the next group while we execute this one */
int read_all_commands(const char *filename,
                      char queue[][MAX_CMD_LEN], int max_cmds)
{
    char full_path[MAX_PATH_LEN];
    char line[MAX_CMD_LEN];
    FILE *fp;
    int count = 0;
    int len;
    build_path(full_path, filename);
    /* size pre-check before ANY file open (user directive): the poll
     * loop runs every 100ms — skip fopen/clear entirely while the file
     * is absent or empty */
    {
        struct ffblk fb;
        if (findfirst(full_path, &fb, 0) != 0 || fb.ff_fsize == 0) {
            return 0;   /* nothing to do: no open, no clear */
        }
    }
    fp = fopen(full_path, "r");
    if (!fp) return 0;
    while (count < max_cmds
           && fgets(line, sizeof(line), fp) != NULL) {
        len = strlen(line);
        while (len > 0 && (line[len-1] == '\n' || line[len-1] == '\r')) {
            line[--len] = '\0';
        }
        if (len > 0) {
            strcpy(queue[count], line);
            count++;
        }
    }
    fclose(fp);
    if (count > 0) {
        /* detach the queue from the file ONLY when something was read:
         * clearing an already-empty file every poll (100ms) spams the
         * log with [INPUT] Cleared */
        clear_file(filename);
        if (strcmp(filename, INPUT_FILE) == 0) {
            log_msg("[INPUT] Queued %d command(s)", count);
        }
    }
    return count;
}

/* Read a line from file, strip newline */
int read_line(const char *filename, char *buf, int maxlen)
{
    char full_path[MAX_PATH_LEN];
    FILE *fp;
    int len;
    build_path(full_path, filename);
    fp = fopen(full_path, "r");
    if (!fp) return 0;
    if (fgets(buf, maxlen, fp)) {
        len = strlen(buf);
        while (len > 0 && (buf[len-1] == '\n' || buf[len-1] == '\r')) {
            buf[--len] = '\0';
        }
        fclose(fp);
        if (strcmp(filename, INPUT_FILE) == 0 && strlen(buf) > 0) {
            log_msg("[INPUT] Read command: %s", buf);
        }
        return 1;
    }
    fclose(fp);
    return 0;
}

/* Clear file contents */
void clear_file(const char *filename)
{
    char full_path[MAX_PATH_LEN];
    FILE *fp;
    build_path(full_path, filename);
    fp = fopen(full_path, "w");
    if (fp) fclose(fp);
    if (strcmp(filename, INPUT_FILE) == 0) {
        log_msg("[INPUT] Cleared");
    } else if (strcmp(filename, OUTPUT_FILE) == 0) {
        log_msg("[OUTPUT] Cleared");
    } else {
        log_msg("[FILE] Cleared: %s", full_path);
    }
}

/* Execute command and capture output to file */
/* DOS redirection: use '> file' for stdout, stderr goes to console */
/* For capturing stderr too, would need a batch file wrapper */
/* SEND (user directive): run WITHOUT output redirection — output goes
 * to the DOS console (interactive commands: echo/pause etc.). No
 * output.txt involvement at all. */
void send_command(const char *cmd)
{
    int rc;
    log_msg("[SEND] Executing (no redirect): %s", cmd);
    if (!dry_run) {
        rc = system(cmd);
        log_msg("[SEND] exitcode: %d", rc);
    } else {
        log_msg("[DRY-RUN] Would send: %s", cmd);
    }
}

void execute_command(const char *cmd)
{
    FILE *out_fp;
    char full_cmd[MAX_CMD_LEN + MAX_PATH_LEN + 50];
    char output_path[MAX_PATH_LEN];

    log_msg("[EXEC] Executing command: %s", cmd);

    build_path(output_path, OUTPUT_FILE);
    out_fp = fopen(output_path, "w");
    if (!out_fp) {
        log_msg("[ERROR] Failed to open output file for writing");
        return;
    }

    /* DOS-compatible redirection: only stdout to file, stderr to console */
    sprintf(full_cmd, "%s > %s", cmd, output_path);

    fprintf(out_fp, "[cmder] Executing: %s\n", cmd);
    fflush(out_fp);
    fclose(out_fp);
    out_fp = NULL;

    if (!dry_run) {
        /* output_path MUST be closed here: system() redirects the
         * child's stdout to the SAME file — holding a second write
         * handle across system() breaks tools like tlink (silent
         * failure after the banner) */
        int rc = system(full_cmd);
        out_fp = fopen(output_path, "a");
        if (out_fp) {
            fprintf(out_fp, "\n[cmder] exitcode: %d\n", rc);
            fclose(out_fp);
            out_fp = NULL;
        }
    } else {
        log_msg("[DRY-RUN] Would execute: %s", full_cmd);
    }

    out_fp = fopen(output_path, "a");
    if (out_fp) {
        fprintf(out_fp, "\n[cmder] Done.\n");
        fclose(out_fp);
    }
    log_msg("[OUTPUT] Written to %s", output_path);
}
