#!/usr/bin/perl
#
# Mammotion Mower — LoxBerry plugin CGI.
#
# Renders inside the LoxBerry shell (lbheader/lbfooter).
#   ?view=status    the mower on the lawn, live values from the MQTT broker
#                   (default as soon as an account is set up)
#   ?view=settings  the form; reads/writes config/default.json and restarts
#                   the daemon on save
#   ?view=garden    draw the own garden on a map, shown on the status page
#   ?part=1         only the inner part of the status view, for the refresh
# Texts: templates/lang/, look: mower.css

use strict;
use warnings;

use CGI;
use HTML::Template;
use JSON ();
use POSIX ();
use Time::HiRes ();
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

# The garden drawn on the map: corners of the lawn, place of the dock and the
# background. The daemon does not need it, so no restart.
elsif ($is_post && defined $cgi->param("garden")) {
    my $json = scalar $cgi->param("garden");
    my $new  = $json eq "" ? undef : checked_garden(eval { JSON::decode_json($json) });
    if ($json ne "" && !$new) {
        $errormsg = $L{"GARDEN.INVALID"};
    } else {
        if ($new) { $cfg->{garden} = $new } else { delete $cfg->{garden} }
        $cfgobj->write();
        chmod 0600, $cfgfile;
        print $cgi->redirect(-uri => "index.cgi?view=" . ($new ? "status&garden=1" : "garden"), -status => "303 See Other");
        exit 0;
    }
}

# Returns a clean copy, or undef if this is not a garden
sub checked_garden {
    my ($g) = @_;
    return undef unless ref $g eq "HASH" && ref $g->{lawn} eq "ARRAY" && @{ $g->{lawn} } >= 3 && @{ $g->{lawn} } <= 200;
    my $point = sub {
        my ($p) = @_;
        return undef unless ref $p eq "ARRAY" && @$p == 2 && !grep { !defined $_ || ref $_ || !/^-?\d{1,3}(\.\d+)?$/ } @$p;
        return undef if abs $p->[0] > 85 || abs $p->[1] > 180;
        return [ map { sprintf("%.7f", $_) + 0 } @$p ];
    };
    my @lawn = map { $point->($_) || return undef } @{ $g->{lawn} };
    my $dock = $point->($g->{dock}) || $lawn[0];
    for my $i (0, 1) {      # a garden, not a country
        my @v = sort { $a <=> $b } map { $_->[$i] } @lawn, $dock;
        return undef if $v[-1] - $v[0] > 0.05;
    }
    return { lawn => \@lawn, dock => $dock, aerial => $g->{aerial} ? 1 : 0 };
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
$notice   = $L{"GARDEN.SAVED"} if ($cgi->param("garden") // "") eq "1" && !$is_post;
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

# ------------------------------------------------- the lawn in the picture ---
# Either the drawn garden on its map or a sketch. All values in units of the
# picture, which is 860 wide and starts at 20, 10.
my $OSM_TILES    = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
my $AERIAL_TILES = "https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/{z}/{y}/{x}.jpeg";
my $garden       = checked_garden($cfg->{garden});
my %SKETCH = (
    path => "M92 78C140 34 250 60 330 46S520 28 590 74s78 116 50 188-120 78-220 66-190 22-270-6-98-82-90-142 10-80 32-102z",
    from => 60, to => 650, dock => [806, 190], height => 360, across => sub { (190, 64) },
);

sub picture {
    return \%SKETCH unless $garden;
    my $pi = 4 * atan2(1, 1);
    # Web Mercator, the projection of the map tiles: the world is 1 x 1
    my $flat = sub {
        my ($lat, $lon) = @{ $_[0] };
        my $r = $lat * $pi / 180;
        return [ ($lon + 180) / 360, (1 - log(sin($r) / cos($r) + 1 / cos($r)) / $pi) / 2 ];
    };
    my ($w, $h) = (860, 440);
    my @lawn = map { $flat->($_) } @{ $garden->{lawn} };
    my $dock = $flat->($garden->{dock});
    my @xs = sort { $a <=> $b } map { $_->[0] } @lawn, $dock;
    my @ys = sort { $a <=> $b } map { $_->[1] } @lawn, $dock;
    my $scale = 256 * 2**21;                        # not closer than useful
    for ([$xs[-1] - $xs[0], $w - 150], [$ys[-1] - $ys[0], $h - 130]) {
        $scale = $_->[1] / $_->[0] if $_->[0] > 0 && $_->[1] / $_->[0] < $scale;
    }
    my ($left, $top) = (($xs[0] + $xs[-1]) / 2 * $scale - $w / 2, ($ys[0] + $ys[-1]) / 2 * $scale - $h / 2);
    my $place = sub { [ $_[0][0] * $scale - $left + 20, $_[0][1] * $scale - $top + 10 ] };
    @lawn = map { $place->($_) } @lawn;
    @xs   = sort { $a <=> $b } map { $_->[0] } @lawn;

    my $zoom = POSIX::floor(log($scale / 256) / log(2) + 0.5);
    $zoom = 19 if $zoom > 19;
    my $size = $scale / 2**$zoom;
    my $url  = $garden->{aerial} ? $cfg->{map_aerial_url} || $AERIAL_TILES : $cfg->{map_tiles_url} || $OSM_TILES;
    my @tiles;
    for my $y (POSIX::floor($top / $size) .. POSIX::floor(($top + $h) / $size)) {
        for my $x (POSIX::floor($left / $size) .. POSIX::floor(($left + $w) / $size)) {
            my %at = (x => $x, y => $y, z => $zoom);
            (my $src = $url) =~ s/\{([xyz])\}/$at{$1}/g;
            push @tiles, { SRC => $src, X => sprintf("%.1f", $x * $size - $left + 20), Y => sprintf("%.1f", $y * $size - $top + 10), SIZE => sprintf("%.1f", $size + 0.5) };
        }
    }
    # Middle and half length of the longest lane at x
    my $across = sub {
        my ($x) = @_;
        my @cut;
        for my $i (0 .. $#lawn) {
            my ($p, $q) = ($lawn[$i - 1], $lawn[$i]);
            next if ($p->[0] <= $x) == ($q->[0] <= $x);
            push @cut, $p->[1] + ($x - $p->[0]) / ($q->[0] - $p->[0]) * ($q->[1] - $p->[1]);
        }
        @cut = sort { $a <=> $b } @cut;
        my ($mid, $half) = ($lawn[0][1], 0);
        while (my ($from, $to) = splice @cut, 0, 2) {
            ($mid, $half) = (($from + $to) / 2, ($to - $from) / 2) if defined $to && ($to - $from) / 2 > $half;
        }
        return ($mid, $half > 40 ? $half - 40 : 0);
    };
    return {
        path => "M" . join("L", map { sprintf("%.1f %.1f", @$_) } @lawn) . "z",
        from => $xs[0], to => $xs[-1], dock => $place->($dock), height => $h, across => $across,
        tiles => \@tiles, aerial => $garden->{aerial},
    };
}
my $lawn = picture();

sub mower {
    my ($seg, $v) = @_;
    my $n = sub { my $x = $v->{ $_[0] }; defined $x && $x =~ /^-?\d+(\.\d+)?$/ ? $x + 0 : 0 };
    my $mode = $n->("activity_mode");
    # No report yet: the daemon sends only "online", before 1.1.0 it sent zeros
    my $silent = !grep { $n->($_) } qw(activity_mode battery_percent charge_state maintenance_work_time_s gps_stars);

    my ($key, $place, @commands) = $silent ? ("NODATA", "off") : @{ $MODE{$mode} || ["OTHER", "lawn"] };
    ($key, $place, @commands) = ("OFFLINE", "off") if defined $v->{online} && !$n->("online");
    ($key, $place, @commands) = ("DOCKED", "dock", "start_task") if $key eq "READY" && $n->("charge_state");
    @commands = () unless $commands_on && $daemon_running;

    my $job  = $key =~ /^(WORKING|PAUSED|CHARGEPAUSE|RETURNING)$/ && $n->("area_m2");
    my $done = $n->("progress_percent");
    $done = 100 if $done > 100;
    # The mown part reaches from the left edge of the lawn to $x, there is the mower
    my ($from, $to) = @$lawn{qw(from to)};
    my $x    = $from + ($to - $from) * ($job ? $done : 100) / 100;
    my $edge = $to - $from > 120 ? 40 : ($to - $from) / 3;
    my $at_x = !$job ? ($from + $to) / 2 : $x < $from + $edge ? $from + $edge : $x > $to - $edge ? $to - $edge : $x;
    my ($at_y, $reach) = $lawn->{across}->($at_x);
    my $dock = $lawn->{dock};
    ($at_x, $at_y) = @$dock if $place eq "dock" || $place eq "off";
    ($at_x, $at_y) = (($at_x + $dock->[0]) / 2, ($at_y + $dock->[1]) / 2) if $place eq "way";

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
        MOWN     => sprintf("%.0f", $x), AT_X => sprintf("%.0f", $at_x), AT_Y => sprintf("%.0f", $at_y), REACH => sprintf("%.0f", $reach),
        LAWN     => $lawn->{path}, HEIGHT => $lawn->{height}, REAL => $garden ? 1 : 0, AERIAL => $lawn->{aerial}, TILES => $lawn->{tiles} || [],
        DOCK_X   => sprintf("%.0f", $dock->[0]), DOCK_Y => sprintf("%.0f", $dock->[1]),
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
$view = "garden" if defined $cgi->param("garden") && $errormsg;
$view = $creds_missing ? "settings" : "status" unless $view =~ /^(settings|status|garden)$/;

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
    @mowers = map { mower($_, $seen{$_}) } grep { !/^rtk/ && (defined $seen{$_}{activity_mode} || defined $seen{$_}{online}) } sort keys %seen;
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

# Where the map starts: the drawn garden, otherwise the RTK station of the mower
my $map = "";
if ($view eq "garden") {
    my %start = (garden => $garden);
    if (!$garden && $cfg->{enabled}) {
        my $values = read_topics() || {};
        for my $topic (sort grep { m{/rtk_latitude_deg$} } keys %$values) {
            (my $other = $topic) =~ s/latitude/longitude/;
            my @at = map { ($values->{$_} // "") =~ /^(-?\d+(?:\.\d+)?)$/ ? $1 + 0 : 0 } $topic, $other;
            $start{station} = \@at if $at[0] || $at[1];
        }
    }
    $start{tiles}  = $cfg->{map_tiles_url}  || $OSM_TILES;
    $start{aerial} = $cfg->{map_aerial_url} || $AERIAL_TILES;
    $start{search} = $cfg->{map_search_url} || "https://photon.komoot.io/api/";
    $start{lang}   = $german ? "de" : "en";
    $map = JSON->new->canonical->encode(\%start);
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
    MAP                   => $map,
    HAS_GARDEN            => $garden ? 1 : 0,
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
$htmlhead .= "<link rel='stylesheet' href='leaflet/leaflet.css'><script src='leaflet/leaflet.js'></script>" if $view eq "garden";
LoxBerry::Web::lbheader("Mammotion Mower", "https://github.com/jovd83/LoxBerry-Plugin-mammotion-mower", "");
print $template->output;
LoxBerry::Web::lbfooter();

exit 0;
