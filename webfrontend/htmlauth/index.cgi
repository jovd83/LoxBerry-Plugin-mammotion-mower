#!/usr/bin/perl
#
# Mammotion Mower — LoxBerry plugin CGI.
#
# Renders inside the LoxBerry shell (lbheader/lbfooter), reads/writes
# config/default.json, restarts the daemon on save. Mirrors the
# loxberry-integrator skill's reference baseline.

use strict;
use warnings;

use CGI;
use HTML::Template;
use LoxBerry::JSON;
use LoxBerry::System;
use LoxBerry::Web;

my $cgi      = CGI->new;
my $version  = "1.1.0";
my $cfgfile  = "$lbpconfigdir/default.json";
my $cfgobj   = LoxBerry::JSON->new();
my $cfg      = -f $cfgfile ? $cfgobj->open(filename => $cfgfile) : {};
my $saved    = 0;
my $errormsg = "";

# ---------------------------------------------------------------- save ---
if ($cgi->request_method eq "POST" && defined $cgi->param("save")) {

    $cfg->{enabled} = $cgi->param("enabled") ? 1 : 0;

    my $form_email = scalar $cgi->param("account_email") // "";
    $form_email    =~ s/^\s+|\s+$//g;
    $cfg->{account_email} = $form_email;

    my $new_password = scalar $cgi->param("account_password");
    if (defined $new_password && $new_password ne "") {
        $new_password =~ s/^\s+|\s+$//g;
        $cfg->{account_password} = $new_password if $new_password ne "";
    }

    my $poll = int($cgi->param("poll_interval_seconds") || 60);
    $poll = 10   if $poll < 10;
    $poll = 3600 if $poll > 3600;
    $cfg->{poll_interval_seconds} = $poll;

    $cfg->{use_loxberry_mqtt}          = $cgi->param("use_loxberry_mqtt")          ? 1 : 0;
    $cfg->{register_mqtt_subscription} = $cgi->param("register_mqtt_subscription") ? 1 : 0;
    $cfg->{enable_commands}            = $cgi->param("enable_commands")            ? 1 : 0;

    my $prefix = scalar $cgi->param("mqtt_topic_prefix") // "mammotion";
    $prefix =~ s/^\s+|\s+$//g;
    $prefix =~ s{[^A-Za-z0-9_.-]+}{_}g;
    $prefix = "mammotion" if $prefix eq "";
    $cfg->{mqtt_topic_prefix} = $prefix;

    my $suffix = scalar $cgi->param("command_topic_suffix") // "set";
    $suffix =~ s/^\s+|\s+$//g;
    $suffix =~ s{[^A-Za-z0-9_.-]+}{_}g;
    $suffix = "set" if $suffix eq "";
    $cfg->{command_topic_suffix} = $suffix;

    # Manual MQTT broker fallback fields
    $cfg->{mqtt_host} = scalar $cgi->param("mqtt_host") || "localhost";
    my $mqtt_port = int($cgi->param("mqtt_port") || 1883);
    $mqtt_port = 1   if $mqtt_port < 1;
    $mqtt_port = 65535 if $mqtt_port > 65535;
    $cfg->{mqtt_port} = $mqtt_port;
    $cfg->{mqtt_username} = scalar $cgi->param("mqtt_username") || "";
    my $new_mqtt_pw = scalar $cgi->param("mqtt_password");
    if (defined $new_mqtt_pw && $new_mqtt_pw ne "") {
        $new_mqtt_pw =~ s/^\s+|\s+$//g;
        $cfg->{mqtt_password} = $new_mqtt_pw if $new_mqtt_pw ne "";
    }

    $cfg->{debug} = $cgi->param("debug") ? 1 : 0;

    my $ha_ver = scalar $cgi->param("ha_version_tag") // "";
    $ha_ver =~ s/^\s+|\s+$//g;
    $ha_ver = "0.5.47" if $ha_ver eq "";
    $cfg->{ha_version_tag} = $ha_ver;

    if (eval { $cfgobj->write(); 1 }) {
        $saved = 1;
        chmod 0600, $cfgfile;

        # Restart the daemon. Use $lbpplugindir (LoxBerry::System) for the
        # folder name — it carries any uniqueness suffix LoxBerry assigned
        # (e.g. mammotion-mower_ac3) so the path is always correct regardless
        # of how many times the plugin was installed.
        my $daemon = "$lbhomedir/system/daemons/plugins/$lbpplugindir";
        if (-x $daemon) {
            system("$daemon restart >>'$lbplogdir/daemon-restart.log' 2>&1");
        }
    } else {
        $errormsg = "Could not save configuration: $@";
    }
}

# ------------------------------------------------------------ status ---
my $daemon_state   = "unknown";
my $daemon_running = 0;
my $daemon_fault   = "";
my $pidfile        = "$lbplogdir/mammotion-mower.pid";
my $creds_missing  = !($cfg->{account_email} && $cfg->{account_password});
my $logfile        = "$lbplogdir/mammotion-mower.log";
my $log_size       = -f $logfile ? (-s $logfile) : 0;

# Pull the last error/warning line out of the daemon log so the status
# pill can explain *why* the daemon stopped (auth failure, network error,
# etc.) instead of the cryptic "stopped (stale pidfile)".
sub _last_failure_line {
    my $path = shift;
    return "" unless -f $path;
    my @lines;
    if (open(my $fh, "<", $path)) {
        # Read tail efficiently — last ~16 KB is plenty for 50-100 lines.
        my $sz = -s $fh;
        if ($sz > 16384) { seek($fh, -16384, 2); <$fh>; }   # discard partial line
        @lines = <$fh>;
        close $fh;
    }
    # Prefer ERROR/CRITICAL (user-actionable). Fall back to WARNING only if
    # no error was found AND the warning is not the routine MQTT-disconnect
    # noise that fires on every clean shutdown.
    my ($error_hit, $warning_hit) = ("", "");
    for my $ln (reverse @lines) {
        if (!$error_hit && $ln =~ /\b(ERROR|CRITICAL)\b\s+\S+\s*:\s*(.+)$/) {
            $error_hit = $2;
            chomp $error_hit;
            last;
        }
        if (!$warning_hit && $ln =~ /\bWARNING\b\s+\S+\s*:\s*(.+)$/) {
            my $candidate = $1;
            chomp $candidate;
            next if $candidate =~ /Normal disconnection|MQTT disconnected/;
            $warning_hit = $candidate;
        }
    }
    return $error_hit || $warning_hit;
}

if (-f $pidfile) {
    my $pid = do { local (@ARGV, $/) = $pidfile; <> };
    chomp $pid if defined $pid;
    my $cmdline = "";
    if (defined $pid && $pid =~ /^[1-9][0-9]*$/ && open(my $fh, "<", "/proc/$pid/cmdline")) {
        local $/;
        $cmdline = <$fh> // "";
        close $fh;
    }
    my @argv = split /\0/, $cmdline;
    my $is_plugin = @argv >= 2
        && $argv[0] =~ m{(?:^|/)python(?:[0-9]+(?:\.[0-9]+)*)?$}
        && $argv[1] eq "$lbpbindir/mammotion-mower.py";
    if ($is_plugin && kill(0, $pid)) {
        $daemon_state   = "running (PID $pid)";
        $daemon_running = 1;
    } else {
        $daemon_state = "stopped (stale pidfile)";
        $daemon_fault = _last_failure_line($logfile);
    }
} elsif (!$cfg->{enabled}) {
    $daemon_state = "disabled";
} elsif ($creds_missing) {
    $daemon_state = "not configured (enter credentials)";
} else {
    $daemon_state = "stopped";
    $daemon_fault = _last_failure_line($logfile);
}

# ---------- LoxBerry MQTT broker auto-discovery ----------
my $lb_mqtt_host      = "";
my $lb_mqtt_port      = "";
my $lb_mqtt_user      = "";
my $lb_mqtt_available = 0;
eval {
    require LoxBerry::IO;
    my $cred = LoxBerry::IO::mqtt_connectiondetails();
    if ($cred && $cred->{brokerhost}) {
        $lb_mqtt_host      = $cred->{brokerhost};
        $lb_mqtt_port      = $cred->{brokerport};
        $lb_mqtt_user      = $cred->{brokeruser} || "";
        $lb_mqtt_available = 1;
    }
};

# --------------------------------------------------------------- render ---
print $cgi->header(-type => "text/html", -charset => "utf-8");

my $template = HTML::Template->new(
    filename          => "$lbptemplatedir/settings.html",
    die_on_bad_params => 0,
    loop_context_vars => 1,
    global_vars       => 1,
);

$template->param(
    TITLE                 => "Mammotion Mower",
    SAVED                 => $saved,
    ERROR                 => $errormsg,
    DAEMON_STATE          => $daemon_state,
    DAEMON_RUNNING        => $daemon_running,
    DAEMON_FAULT          => $daemon_fault,
    LOG_SIZE              => $log_size,
    LOG_PATH              => $logfile,
    ENABLED               => $cfg->{enabled} ? 1 : 0,
    ACCOUNT_EMAIL         => $cfg->{account_email} || "",
    PASSWORD_SET          => ($cfg->{account_password} && length $cfg->{account_password}) ? 1 : 0,
    POLL_INTERVAL_SECONDS => $cfg->{poll_interval_seconds} || 60,
    USE_LOXBERRY_MQTT     => (exists $cfg->{use_loxberry_mqtt} ? ($cfg->{use_loxberry_mqtt} ? 1 : 0) : 1),
    LB_MQTT_AVAILABLE     => $lb_mqtt_available,
    LB_MQTT_HOST          => $lb_mqtt_host,
    LB_MQTT_PORT          => $lb_mqtt_port,
    LB_MQTT_USER          => $lb_mqtt_user,
    MQTT_HOST             => $cfg->{mqtt_host} || "localhost",
    MQTT_PORT             => $cfg->{mqtt_port} || 1883,
    MQTT_USERNAME         => $cfg->{mqtt_username} || "",
    MQTT_PASSWORD_SET     => ($cfg->{mqtt_password} && length $cfg->{mqtt_password}) ? 1 : 0,
    MQTT_TOPIC_PREFIX     => $cfg->{mqtt_topic_prefix} || "mammotion",
    REGISTER_MQTT_SUB     => (exists $cfg->{register_mqtt_subscription} ? ($cfg->{register_mqtt_subscription} ? 1 : 0) : 1),
    ENABLE_COMMANDS       => (exists $cfg->{enable_commands} ? ($cfg->{enable_commands} ? 1 : 0) : 1),
    COMMAND_TOPIC_SUFFIX  => $cfg->{command_topic_suffix} || "set",
    DEBUG                 => $cfg->{debug} ? 1 : 0,
    HA_VERSION_TAG        => $cfg->{ha_version_tag} || "0.5.47",
    VERSION               => $version,
    SELF_URL              => $ENV{REQUEST_URI} || "",
);

LoxBerry::Web::lbheader("Mammotion Mower", "https://github.com/jovd83/LoxBerry-Plugin-mammotion-mower", "");
print $template->output;
LoxBerry::Web::lbfooter();

exit 0;
