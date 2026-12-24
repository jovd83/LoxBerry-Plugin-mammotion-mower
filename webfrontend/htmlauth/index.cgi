#!/usr/bin/perl
#
# Mammotion Mower — LoxBerry plugin CGI.
#
# Renders inside the LoxBerry shell (lbheader/lbfooter).
#   ?view=status    the mower on the lawn, live values from the MQTT broker
#                   (default as soon as an account is set up)
#   ?view=settings  the form; reads/writes config/default.json and restarts
#                   the daemon on save
#   ?part=1         only the inner part of the status view, for the refresh
# Texts: templates/lang/, look: mower.css

use strict;
use warnings;

use CGI;
use HTML::Template;
use POSIX ();
use Time::HiRes ();
use LoxBerry::JSON;
use LoxBerry::System;
use LoxBerry::Web;

my $cgi      = CGI->new;
my $version  = "1.0.2";
my $cfgfile  = "$lbpconfigdir/default.json";
my $cfgobj   = LoxBerry::JSON->new();
my $cfg      = -f $cfgfile ? $cfgobj->open(filename => $cfgfile) : {};
my $saved    = 0;
my $errormsg = "";
my %L        = LoxBerry::System::readlanguage("language.ini");
my $is_post  = ($cgi->request_method // "") eq "POST";
my $trusted  = $is_post && same_origin();

# A form post must come from this page, not from another web site that is open
# in the same browser. Otherwise that site could start the mower.
sub same_origin {
    my $site = $ENV{HTTP_SEC_FETCH_SITE};
    return $site eq "same-origin" if defined $site;
    my $from = $ENV{HTTP_ORIGIN} || $ENV{HTTP_REFERER} || "";
    my ($host) = $from =~ m{^https?://([^/]+)}i or return 0;
    return scalar grep { defined $_ && lc $_ eq lc $host } $ENV{HTTP_HOST}, $ENV{HTTP_X_FORWARDED_HOST};
}

# ---------------------------------------------------------------- save ---
if ($is_post && !$trusted) {
    $errormsg = $L{"CMD.REFUSED"};
}
elsif ($is_post && defined $cgi->param("save")) {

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
my $daemon_running = 0;
my $daemon_fault   = "";
my $pidfile        = "$lbplogdir/mammotion-mower.pid";
my $creds_missing  = !($cfg->{account_email} && $cfg->{account_password});
my $logfile        = "$lbplogdir/mammotion-mower.log";

# Pull the last error/warning line out of the daemon log so the status
# page can explain *why* the daemon stopped (auth failure, network error,
# etc.).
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
    if ($pid && kill(0, $pid)) {
        $daemon_running = 1;
    } else {
        $daemon_fault = _last_failure_line($logfile);
    }
} elsif ($cfg->{enabled} && !$creds_missing) {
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

# ------------------------------------------------------ live mower values ---
# The daemon publishes everything retained, so one short subscription returns
# the complete current state. Nothing has to be stored in addition.
my $prefix       = $cfg->{mqtt_topic_prefix}    || "mammotion";
my $suffix       = $cfg->{command_topic_suffix} || "set";
my $use_lb_mqtt  = exists $cfg->{use_loxberry_mqtt} ? $cfg->{use_loxberry_mqtt} : 1;
my $commands_on  = exists $cfg->{enable_commands}   ? $cfg->{enable_commands}   : 1;

sub broker {
    my $mqtt;
    eval {
        if ($use_lb_mqtt && $lb_mqtt_available) {
            $mqtt = LoxBerry::IO::mqtt_connect();
        } else {
            require Net::MQTT::Simple;
            local $ENV{MQTT_SIMPLE_ALLOW_INSECURE_LOGIN} = 1;
            $mqtt = Net::MQTT::Simple->new(($cfg->{mqtt_host} || "localhost") . ":" . ($cfg->{mqtt_port} || 1883));
            $mqtt->login($cfg->{mqtt_username}, $cfg->{mqtt_password} // "") if $cfg->{mqtt_username};
        }
        1;
    } or return undef;
    return $mqtt;
}

# Returns the values below the prefix, or undef if the broker does not answer.
sub read_topics {
    my (%topics, $answered);
    my $ok = eval {
        local $SIG{ALRM} = sub { die "timeout\n" };
        alarm 4;
        local $ENV{MQTT_SIMPLE_ALLOW_INSECURE_LOGIN} = 1;
        my $mqtt = broker() or die "no broker\n";
        my $last = Time::HiRes::time();
        my $end  = $last + 1.5;
        $mqtt->subscribe("$prefix/#" => sub {
            my ($topic, $message) = @_;
            $topics{ substr($topic, length($prefix) + 1) } = $message;
            $last = Time::HiRes::time();
        });
        while ((my $now = Time::HiRes::time()) < $end) {
            # Stays false if the broker refuses the login and hangs up
            $answered = $mqtt->tick(0.05);
            last if %topics && $now - $last > 0.15;
        }
        eval { $mqtt->unsubscribe("$prefix/#") };
        alarm 0;
        1;
    };
    alarm 0;
    return $ok && $answered ? \%topics : undef;
}

# Commands offered on the status page (the daemon knows some more).
my %COMMAND = map { $_ => 1 } qw(start_task pause resume cancel return_to_dock);
my $notice  = "";
my $command = scalar $cgi->param("command");

if ($trusted && defined $command && $commands_on) {
    my $device = scalar $cgi->param("device") // "";
    my $sent   = 0;
    if ($COMMAND{$command} && $device =~ /^[a-z0-9_.-]+$/) {
        $sent = eval {
            local $SIG{ALRM} = sub { die "timeout\n" };
            alarm 4;
            local $ENV{MQTT_SIMPLE_ALLOW_INSECURE_LOGIN} = 1;
            my $mqtt = broker() or die "no broker\n";
            $mqtt->publish("$prefix/$device/$suffix/$command", "1");
            my $up = $mqtt->tick(0.1);
            alarm 0;
            $up;
        } ? 1 : 0;
        alarm 0;
    }
    # Redirect, so that a reload of the page does not send the command again
    print $cgi->redirect(-uri => "index.cgi?view=status&" . ($sent ? "sent=1" : "failed=1"), -status => "303 See Other");
    exit 0;
}
$notice   = $L{"CMD.SENT"}   if $cgi->param("sent");
$errormsg = $L{"CMD.FAILED"} if $cgi->param("failed") && !$errormsg;

# --------------------------------------------------- values for the page ---
my $german = LoxBerry::System::lblanguage() eq "de";

sub num {
    my ($value, $digits) = @_;
    my $text = defined $digits ? sprintf("%.${digits}f", $value) : $value;
    $text =~ s/\./,/ if $german;
    $text =~ s/^-/&minus;/;
    return $text;
}

sub duration {
    my ($minutes) = @_;
    my $h = int($minutes / 60);
    return ($h ? "$h <small>h</small> " : "") . ($minutes % 60) . " <small>min</small>";
}

sub clock {
    my ($epoch) = @_;
    return $L{"VAL.NEVER"} unless defined $epoch && $epoch =~ /^\d+$/ && $epoch > 0;
    my @t     = localtime $epoch;
    my $today = POSIX::strftime("%Y%m%d", @t) eq POSIX::strftime("%Y%m%d", localtime);
    return POSIX::strftime($today ? "%H:%M" : $german ? "%d.%m.%Y, %H:%M" : "%Y-%m-%d, %H:%M", @t);
}

# activity_mode (WorkMode in PyMammotion): text, place in the picture, commands
my %MODE = (
    2  => ["OFFLINE",     "off"],       3  => ["OFFLINE",   "off"],    12 => ["OFFLINE", "off"],
    8  => ["LOCKED",      "stop"],      17 => ["LOCKED",    "stop"],
    10 => ["STARTING",    "lawn"],
    11 => ["READY",       "lawn",  "start_task", "return_to_dock"],
    13 => ["WORKING",     "mow",   "pause", "return_to_dock"],
    14 => ["RETURNING",   "way"],       47 => ["RETURNING", "way"],
    15 => ["CHARGING",    "dock",  "start_task"],
    16 => ["UPDATING",    "dock"],      22 => ["UPDATING",  "dock"],   51 => ["UPDATING", "dock"], 52 => ["UPDATING", "dock"],
    18 => ["ERROR",       "stop"],      23 => ["ERROR",     "stop"],   37 => ["ERROR",    "stop"],
    19 => ["PAUSED",      "lawn",  "resume", "return_to_dock", "cancel"],
    46 => ["PAUSED",      "lawn"],
    20 => ["MANUAL",      "lawn"],
    39 => ["CHARGEPAUSE", "dock",  "resume", "cancel"],
    45 => ["EXPLORING",   "mow"],
    48 => ["SLEEPING",    "off"],
    50 => ["CHARGING",    "dock"],
    (map { $_ => ["EDITING", "lawn"] } 31, 32, 34, 35, 36, 38, 43, 44),
);
my %CMD_TEXT = (start_task => "START", pause => "PAUSE", resume => "RESUME", cancel => "CANCEL", return_to_dock => "DOCK");

sub mower {
    my ($seg, $v) = @_;
    my $n = sub { my $x = $v->{ $_[0] }; defined $x && $x =~ /^-?\d+(\.\d+)?$/ ? $x + 0 : 0 };
    my $mode = $n->("activity_mode");
    # A mower that is switched off is "online" for the cloud, but all values are 0
    my $silent = !grep { $n->($_) } qw(activity_mode battery_percent charge_state maintenance_work_time_s gps_stars);

    my ($key, $place, @commands) = $silent ? ("NODATA", "off") : @{ $MODE{$mode} || ["OTHER", "lawn"] };
    ($key, $place, @commands) = ("OFFLINE", "off") if !$silent && defined $v->{online} && !$n->("online");
    ($key, $place, @commands) = ("DOCKED", "dock", "start_task") if $key eq "READY" && $n->("charge_state");
    @commands = () unless $commands_on && $daemon_running;

    my $job  = $key =~ /^(WORKING|PAUSED|CHARGEPAUSE|RETURNING)$/ && $n->("area_m2");
    my $done = $n->("progress_percent");
    $done = 100 if $done > 100;
    # The lawn in the picture reaches from x = 60 to x = 650
    my $x = 60 + 5.9 * ($job ? $done : 100);
    my $at = $place eq "dock" || $place eq "off" ? 806 : $place eq "way" ? 716 : $job ? ($x < 100 ? 100 : $x > 608 ? 608 : $x) : 350;

    my @facts;
    my $fact = sub { my ($label, $value, $unit) = @_; push @facts, { LABEL => $L{"VAL.$label"}, VALUE => $value, UNIT => $unit // "" } };
    if ($job) {
        $fact->("PROGRESS", num($done), "%");
        $fact->("AREA", num($n->("area_m2")), "m&sup2;");
        $fact->("LEFT", duration($n->("left_time_min"))) if $n->("left_time_min");
    }
    $fact->("HEIGHT", num($n->("blade_height_mm")), "mm") if $n->("blade_height_mm") > 0;

    my (@net, @care);
    my $row = sub { my ($list, $label, $value) = @_; push @$list, { LABEL => $L{"VAL.$label"}, VALUE => $value } };
    unless ($silent) {
        my $pos = $n->("positioning_mode");
        $pos = 1 if $pos == 2;
        $row->(\@net, "POSITION", $L{"VAL.POS$pos"}) if defined $v->{positioning_mode} && $L{"VAL.POS$pos"};
        $row->(\@net, "SATELLITES", num($n->("gps_stars"))) if $n->("gps_stars");
        $row->(\@net, "WIFI",   num($n->("wifi_rssi")) . " dBm") if $n->("wifi_rssi");
        $row->(\@net, "MOBILE", num($n->("mnet_rssi")) . " dBm") if $n->("mnet_rssi");
        $row->(\@net, "BLE",    num($n->("ble_rssi"))  . " dBm") if $n->("ble_rssi");
        my ($used, $warn) = ($n->("blade_used_time_s"), $n->("blade_used_warn_time_s"));
        $row->(\@care, "BLADES", num(int($used / 3600)) . ($warn ? " $L{'VAL.BLADES_OF'} " . num(int($warn / 3600)) : "") . " h") if defined $v->{blade_used_time_s};
        $care[-1]{ALERT} = $L{"VAL.BLADES_WARN"} if @care && $warn && $used >= $warn;
        $row->(\@care, "WORKTIME", num(int($n->("maintenance_work_time_s") / 3600)) . " h") if $n->("maintenance_work_time_s");
        $row->(\@care, "DISTANCE", num($n->("maintenance_distance_m") / 1000, 1) . " km") if $n->("maintenance_distance_m");
        $row->(\@care, "CYCLES", num($n->("maintenance_bat_cycles"))) if $n->("maintenance_bat_cycles");
    }

    return {
        NAME     => uc $seg, SEG => $seg, ID => $seg,
        STATE    => $L{"STATE.$key"} . ($key eq "OTHER" ? " $mode" : ""),
        HINT     => $L{"STATE.${key}_HINT"} // "",
        PLACE    => $place, TONE => $key =~ /^(ERROR|LOCKED)$/ ? "bad" : $key =~ /^(PAUSED|OTHER)$/ ? "wait" : $place eq "off" ? "off" : "good",
        MOWN     => sprintf("%.0f", $x - 40), AT => sprintf("%.0f", $at),
        BATTERY  => $silent ? "" : $n->("battery_percent"), HAS_BATTERY => !$silent, BATTERY_LOW => $n->("battery_percent") < 20,
        CHARGING => $key =~ /^CHARG/ ? 1 : 0,
        FACTS    => \@facts, NET => \@net, CARE => \@care, DETAILS => (@net || @care) ? 1 : 0,
        SINCE    => clock($v->{_last_update_epoch}),
        COMMANDS => [ map { my $c = $_; {
            COMMAND => $c, TEXT => $L{"CMD.$CMD_TEXT{$c}"}, MAIN => $c eq $commands[0] ? 1 : 0, ICON => $c,
            CONFIRM => $c eq "start_task" ? $L{"CMD.CONFIRM_START"} : $c eq "cancel" ? $L{"CMD.CONFIRM_CANCEL"} : "",
            SEG => $seg } } @commands ],
    };
}

my $part   = $cgi->param("part") ? 1 : 0;
my $view   = scalar $cgi->param("view") // "";
$view = "settings" if defined $cgi->param("save");
$view = $creds_missing ? "settings" : "status" unless $view eq "settings" || $view eq "status";

my (@mowers, @topics, $lead, $lead_hint, $lead_settings);
if ($view eq "status") {
    my $values = $cfg->{enabled} && !$creds_missing ? read_topics() : {};
    my %seen;
    for my $topic (sort keys %{ $values || {} }) {
        my ($seg, $key, $more) = split m{/}, $topic, 3;
        next if defined $more;                      # commands
        push @topics, { TOPIC => "$prefix/$topic", VALUE => $values->{$topic} };
        $seen{$seg}{$key} = $values->{$topic} if defined $key;
    }
    my $status = $values ? $values->{_status} // "" : "";
    my $why = !$cfg->{enabled} ? "DISABLED" : $creds_missing ? "NOCREDS" : !$values ? "NOBROKER"
            : $status eq "auth_failed" ? "AUTH" : !$daemon_running ? "STOPPED" : $status eq "error" ? "ERROR" : "";
    $daemon_fault ||= $values->{_last_error} // "" if $why =~ /^(AUTH|ERROR)$/;
    # An RTK base station is part of the account as well, but does not mow
    @mowers = map { mower($_, $seen{$_}) } grep { !/^rtk/ && defined $seen{$_}{activity_mode} } sort keys %seen;
    if (!$why && !@mowers) {
        $why = defined $values->{_device_count} && $values->{_device_count} eq "0" ? "NODEVICE" : "STARTING";
    }
    if ($why) {
        $lead          = $L{"SVC.$why"};
        $lead_hint     = $L{"SVC.${why}_HINT"} // "";
        $lead_settings = $why ne "STARTING";
        @mowers        = () if $why =~ /^(DISABLED|NOCREDS|NOBROKER)$/;
    }
}

# --------------------------------------------------------------- render ---
my $template = HTML::Template->new(
    filename          => "$lbptemplatedir/$view.html",
    die_on_bad_params => 0,
    loop_context_vars => 1,
    global_vars       => 1,
);

$template->param(
    %L,
    MOWERS                => \@mowers,
    TOPICS                => \@topics,
    LEAD                  => $lead,
    LEAD_HINT             => $lead_hint,
    LEAD_SETTINGS         => $lead_settings,
    PART                  => $part,
    NOTICE                => $notice,
    LOG_URL               => "/admin/system/tools/logfile.cgi?logfile=plugins/$lbpplugindir/mammotion-mower.log&header=html&format=template",
    SAVED                 => $saved,
    ERROR                 => $errormsg,
    DAEMON_RUNNING        => $daemon_running,
    DAEMON_FAULT          => $daemon_fault,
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
);

if ($part) {
    print "Content-Type: text/html; charset=utf-8\nCache-Control: no-store\n\n", $template->output;
    exit 0;
}

# The time stamp makes browsers load the new look after an update
our $htmlhead = "<link rel='stylesheet' href='mower.css?v=" . ((stat("$lbphtmlauthdir/mower.css"))[9] // 0) . "'>";
LoxBerry::Web::lbheader("Mammotion Mower", "https://github.com/jovd83/LoxBerry-Plugin-mammotion-mower", "");
print $template->output;
LoxBerry::Web::lbfooter();

exit 0;
