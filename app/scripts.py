"""The RouterOS agent script, generated per router.

The router polls the server every 15 s over HTTPS (no open ports, no tunnel, no
public IP needed). It only runs a fixed list of actions; values arrive as
variables, never as code, so nothing sent by the server is ever parsed as script.
"""
from __future__ import annotations

AGENT_VERSION = "1.1"

HEAD = r'''# K-Mall agent {VER} - {RID} - User Manager v{UM}
:local URL "{URL}"
:local RID "{RID}"
:local TOK "{TOK}"
:local UM "{UM}"
:local FS "\1F"
:local RS "\1E"
:global kmBusy
:global kmRes
:global kmSync
:local now [/system resource get uptime]
:local run true
:if ([:typeof $kmBusy] = "time") do={
  :if (($now - $kmBusy) < 00:03:00) do={ :set run false }
}
:if ($run) do={
:set kmBusy $now
:if ([:typeof $kmRes] != "str") do={ :set kmRes "" }
:local H ("H" . $FS . $RID . $FS . $TOK . $FS . $UM . $FS . [/system identity get name] . $FS . [/system resource get version] . $FS . [/system resource get board-name] . $FS . [/system resource get uptime] . $FS . [/system resource get cpu-load] . $FS . [/system resource get free-memory] . $FS . [/system resource get total-memory] . $FS)
:local loops 0
:local more true
:local ok true
:while ($more && $ok && ($loops < 10)) do={
  :set loops ($loops + 1)
  :set more false
  :local body ($H . "poll" . $RS . $kmRes)
  :foreach i in=[/ip hotspot active find] do={
    :local a [/ip hotspot active get $i]
    :set body ($body . "A" . $FS . ($a->"user") . $FS . ($a->"address") . $FS . ($a->"mac-address") . $FS . ($a->"uptime") . $FS . ($a->"bytes-in") . $FS . ($a->"bytes-out") . $FS . ($a->"login-by") . $RS)
  }
  :local data ""
  :do {
    :local r [/tool fetch url=$URL http-method=post http-data=$body output=user as-value]
    :set data ($r->"data")
    :set kmRes ""
  } on-error={ :set ok false; :log warning "kmall: server unreachable" }
  :local pos 0
  :local L [:len $data]
  :while ($ok && ($pos < $L)) do={
    :local e [:find $data $RS ($pos - 1)]
    :if ([:typeof $e] = "nil") do={ :set e $L }
    :local rec [:pick $data $pos $e]
    :set pos ($e + 1)
    :local f [:toarray ""]
    :local p 0
    :local RL [:len $rec]
    :while ($p <= $RL) do={
      :local q [:find $rec $FS ($p - 1)]
      :if ([:typeof $q] = "nil") do={ :set q $RL }
      :if ($q > $p) do={ :set f ($f , [:pick $rec $p $q]) } else={ :set f ($f , "") }
      :set p ($q + 1)
    }
    :local t ($f->0)
    :if ($t = "Y") do={ :set kmSync true }
    :if ($t = "E") do={ :log warning ("kmall: " . ($f->1)); :set ok false }
    :if ($t = "C") do={
      :set more true
      :local id ($f->1)
      :local act ($f->2)
      :local a1 ($f->3)
      :local a2 ($f->4)
      :local a3 ($f->5)
      :local a4 ($f->6)
      :local st "err"
      :if ([:len $a1] > 0) do={
        :do {
'''

COMMON_ACTIONS = r'''
          :if ($act = "kick") do={ /ip hotspot active remove [/ip hotspot active find user=$a1]; :set st "ok" }
          :if ($act = "hkick") do={ /ip hotspot host remove [/ip hotspot host find mac-address=$a1]; :set st "ok" }
          :if ($act = "badd") do={
            :if ([:len [/ip hotspot ip-binding find mac-address=$a1]] = 0) do={
              :if ([:len $a4] > 0) do={ /ip hotspot ip-binding add mac-address=$a1 type=$a2 comment=$a3 server=$a4 } else={ /ip hotspot ip-binding add mac-address=$a1 type=$a2 comment=$a3 }
              :set st "ok"
            }
          }
          :if (($act = "bdel") || ($act = "ben") || ($act = "bdis") || ($act = "bcom")) do={
            :if ([/ip hotspot ip-binding get $a1 mac-address] = $a2) do={
              :local wasOn ([/ip hotspot ip-binding get $a1 disabled] = false)
              :if ($act = "bdel") do={ /ip hotspot ip-binding remove $a1 }
              :if ($act = "ben") do={ /ip hotspot ip-binding enable $a1 }
              :if ($act = "bdis") do={ /ip hotspot ip-binding disable $a1 }
              :if ($act = "bcom") do={ /ip hotspot ip-binding set $a1 comment=$a3 }
              :if ((($act = "bdel") || ($act = "bdis")) && $wasOn) do={
                :if ([:len [/ip hotspot ip-binding find mac-address=$a2 disabled=no]] = 0) do={ /ip hotspot host remove [/ip hotspot host find mac-address=$a2] }
              }
              :set st "ok"
            }
          }
'''

UM6_ACTIONS = r'''
          :if ($act = "uadd") do={
            :local cust [/tool user-manager customer get [:pick [/tool user-manager customer find] 0] login]
            /tool user-manager user add customer=$cust username=$a1 password=$a2 comment=$a4
            :if ([:len $a3] > 0) do={ /tool user-manager user create-and-activate-profile [/tool user-manager user find username=$a1] customer=$cust profile=$a3 }
            :set st "ok"
          }
          :if ($act = "uprof") do={
            :local cust [/tool user-manager customer get [:pick [/tool user-manager customer find] 0] login]
            /tool user-manager user create-and-activate-profile [/tool user-manager user find username=$a1] customer=$cust profile=$a2
            :set st "ok"
          }
          :if ($act = "udel") do={
            /ip hotspot active remove [/ip hotspot active find user=$a1]
            /tool user-manager user remove [/tool user-manager user find username=$a1]
            :set st "ok"
          }
          :if ($act = "uen") do={ /tool user-manager user enable [/tool user-manager user find username=$a1]; :set st "ok" }
          :if ($act = "udis") do={ /tool user-manager user disable [/tool user-manager user find username=$a1]; /ip hotspot active remove [/ip hotspot active find user=$a1]; :set st "ok" }
          :if ($act = "upass") do={ /tool user-manager user set [/tool user-manager user find username=$a1] password=$a2; :set st "ok" }
'''

UM7_ACTIONS = r'''
          :if ($act = "uadd") do={
            /user-manager user add name=$a1 password=$a2 comment=$a4
            :if ([:len $a3] > 0) do={ /user-manager user-profile add user=$a1 profile=$a3 }
            :set st "ok"
          }
          :if ($act = "uprof") do={ /user-manager user-profile add user=$a1 profile=$a2; :set st "ok" }
          :if ($act = "udel") do={
            /ip hotspot active remove [/ip hotspot active find user=$a1]
            /user-manager user-profile remove [/user-manager user-profile find user=$a1]
            /user-manager user remove [/user-manager user find name=$a1]
            :set st "ok"
          }
          :if ($act = "uen") do={ /user-manager user enable [/user-manager user find name=$a1]; :set st "ok" }
          :if ($act = "udis") do={ /user-manager user disable [/user-manager user find name=$a1]; /ip hotspot active remove [/ip hotspot active find user=$a1]; :set st "ok" }
          :if ($act = "upass") do={ /user-manager user set [/user-manager user find name=$a1] password=$a2; :set st "ok" }
'''

MID = r'''
        } on-error={ :set st "err" }
      }
      :set kmRes ($kmRes . "R" . $FS . $id . $FS . $st . $RS)
    }
  }
}
:if ($ok && ($kmSync = true)) do={
  :set kmSync false
  :local buf ($H . "sync" . $RS . "SB" . $RS)
  :foreach i in=[/ip hotspot ip-binding find] do={
    :local b [/ip hotspot ip-binding get $i]
    :set buf ($buf . "B" . $FS . ($b->"mac-address") . $FS . ($b->"address") . $FS . ($b->"to-address") . $FS . ($b->"type") . $FS . ($b->"comment") . $FS . ($b->"disabled") . $FS . ($b->"server") . $FS . [:tostr $i] . $RS)
  }
'''

UM6_SYNC = r'''
  :foreach i in=[/tool user-manager profile find] do={
    :local p [/tool user-manager profile get $i]
    :set buf ($buf . "P" . $FS . ($p->"name") . $FS . ($p->"validity") . $FS . ($p->"price") . $FS . ($p->"name-for-users") . $RS)
  }
  :local cnt 0
  :foreach i in=[/tool user-manager user find] do={
    :if ($ok) do={
      :local u [/tool user-manager user get $i]
      :set cnt ($cnt + 1)
      :set buf ($buf . "U" . $FS . ($u->"username") . $FS . ($u->"password") . $FS . ($u->"actual-profile") . $FS . ($u->"disabled") . $FS . ($u->"uptime-used") . $FS . ($u->"download-used") . $FS . ($u->"upload-used") . $FS . ($u->"last-seen") . $FS . ($u->"active-sessions") . $FS . ($u->"comment") . $FS . $RS)
      :if ([:len $buf] > 6000) do={
        :do { /tool fetch url=$URL http-method=post http-data=$buf output=user as-value } on-error={ :set ok false }
        :set buf ($H . "sync" . $RS)
      }
    }
  }
'''

UM7_SYNC = r'''
  :foreach i in=[/user-manager profile find] do={
    :local p [/user-manager profile get $i]
    :set buf ($buf . "P" . $FS . ($p->"name") . $FS . ($p->"validity") . $FS . ($p->"price") . $FS . ($p->"name-for-users") . $RS)
  }
  :local pmP [:toarray ""]
  :local pmS [:toarray ""]
  :foreach j in=[/user-manager user-profile find] do={
    :local up [/user-manager user-profile get $j]
    :local un ($up->"user")
    :set ($pmP->$un) ($up->"profile")
    :set ($pmS->$un) ($up->"state")
  }
  :local cnt 0
  :foreach i in=[/user-manager user find] do={
    :if ($ok) do={
      :local u [/user-manager user get $i]
      :local un ($u->"name")
      :set cnt ($cnt + 1)
      :set buf ($buf . "U" . $FS . $un . $FS . ($u->"password") . $FS . ($pmP->$un) . $FS . ($u->"disabled") . $FS . $FS . $FS . $FS . $FS . $FS . ($u->"comment") . $FS . ($pmS->$un) . $RS)
      :if ([:len $buf] > 6000) do={
        :do { /tool fetch url=$URL http-method=post http-data=$buf output=user as-value } on-error={ :set ok false }
        :set buf ($H . "sync" . $RS)
      }
    }
  }
'''

TAIL = r'''
  :if ($ok) do={
    :set buf ($buf . "SE" . $FS . $cnt . $RS)
    :do { /tool fetch url=$URL http-method=post http-data=$buf output=user as-value } on-error={ :set ok false }
  }
}
:set kmBusy
}
'''


def agent_source(url: str, rid: str, token: str, um: str) -> str:
    if um not in ("6", "7"):
        raise ValueError("um must be 6 or 7")
    actions = UM6_ACTIONS if um == "6" else UM7_ACTIONS
    sync = UM6_SYNC if um == "6" else UM7_SYNC
    head = (HEAD.replace("{VER}", AGENT_VERSION).replace("{RID}", rid)
            .replace("{URL}", url).replace("{TOK}", token).replace("{UM}", um))
    return head + actions + COMMON_ACTIONS + MID + sync + TAIL


def ros_escape(s: str) -> str:
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "$":
            out.append("\\$")
        elif ch == "?":
            out.append("\\?")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    return "".join(out)


POLICY = "read,write,policy,test,sensitive"


def install_rsc(url: str, rid: str, token: str, um: str) -> str:
    """An .rsc file that (re)installs the agent: one script plus one scheduler."""
    src = agent_source(url, rid, token, um)
    # Same layout as RouterOS /export: break between \r and \n so that the
    # whitespace skipped after a continuation never eats the script's indentation.
    source = "\\r\\\n    \\n".join(ros_escape(line) for line in src.splitlines()) + "\\r\\n"
    return "\n".join([
        "# K-Mall agent installer",
        '/system scheduler remove [find name="kmall-agent"]',
        '/system script remove [find name="kmall-agent"]',
        f'/system script add name="kmall-agent" policy={POLICY} source="{source}"',
        f'/system scheduler add name="kmall-agent" interval=15s start-time=startup '
        f'on-event="/system script run kmall-agent" policy={POLICY}',
        ":global kmBusy",
        ":set kmBusy",
        ":global kmSync",
        ":set kmSync true",
        ':log info "kmall: agent installed"',
        "",
    ])


def install_command(base: str, rid: str, token: str, um: str) -> str:
    url = f"{base}/install/{rid}/{token}/{um}.rsc"
    return (f'/tool fetch url="{url}" dst-path=kmall.rsc; :delay 3s; '
            f'/import file-name=kmall.rsc; :delay 1s; /file remove kmall.rsc')


UNINSTALL = ('/system scheduler remove [find name="kmall-agent"]; '
             '/system script remove [find name="kmall-agent"]')
