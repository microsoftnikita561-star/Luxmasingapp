// SPDX-License-Identifier: MIT
using System.Text.Json.Nodes;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;
using CounterStrikeSharp.API.Modules.Utils;
using CounterStrikeSharp.API.Modules.Entities.Constants;
using PhantomAI.State;

namespace PhantomAI.Scenario;

/// <summary>
/// Executes scenario actions sent by the brain (training modes are designed in
/// Python; the plugin only performs concrete, verifiable server actions).
/// Unknown ops are reported back instead of silently ignored.
/// </summary>
public sealed class ScenarioRunner
{
    private readonly Action<string> _log;
    private readonly HashSet<int> _frozen = new();
    public ScenarioRunner(Action<string> log) => _log = log;

    public static CsTeam Team(string? s) => s?.ToUpperInvariant() switch
    {
        "T" => CsTeam.Terrorist,
        "CT" => CsTeam.CounterTerrorist,
        "SPEC" => CsTeam.Spectator,
        _ => CsTeam.None,
    };

    private static CCSPlayerController? P(JsonObject a)
    {
        var slot = a["slot"]?.GetValue<int>() ?? -1;
        var c = slot >= 0 ? Utilities.GetPlayerFromSlot(slot) : null;
        return c is { IsValid: true } ? c : null;
    }

    private static Vector Vec(JsonNode? n) => n is JsonArray a
        ? new Vector(a[0]!.GetValue<float>(), a[1]!.GetValue<float>(), a[2]!.GetValue<float>())
        : new Vector(0, 0, 0);

    /// <returns>list of (op, ok, info) results</returns>
    public List<(string op, bool ok, string info)> Run(JsonArray actions)
    {
        var results = new List<(string, bool, string)>();
        foreach (var n in actions)
        {
            if (n is not JsonObject a) continue;
            string op = a["op"]?.GetValue<string>() ?? "";
            try
            {
                results.Add((op, true, Do(op, a)));
            }
            catch (Exception e)
            {
                results.Add((op, false, e.Message));
                _log($"scenario op {op} failed: {e.Message}");
            }
        }
        return results;
    }

    private string Do(string op, JsonObject a)
    {
        switch (op)
        {
            case "exec":
            {
                var cmd = a["cmd"]!.GetValue<string>();
                Server.ExecuteCommand(cmd);
                return cmd;
            }
            case "add_bot":
            {
                var team = (a["team"]?.GetValue<string>() ?? "CT").ToUpperInvariant() == "T" ? "t" : "ct";
                var diff = a["difficulty"]?.GetValue<int>();
                var name = a["name"]?.GetValue<string>();
                var cmd = $"bot_add_{team}" + (diff.HasValue ? $" {DiffName(diff.Value)}" : "") + (name != null ? $" \"{name}\"" : "");
                Server.ExecuteCommand(cmd);
                return cmd;
            }
            case "kick_bots":
                Server.ExecuteCommand("bot_kick");
                return "bot_kick";
            case "teleport":
            {
                var c = P(a) ?? throw new Exception("no player");
                var pawn = SnapshotBuilder.Pawn(c) ?? throw new Exception("no pawn");
                var ang = a["angles"] is JsonArray an ? new QAngle(an[0]!.GetValue<float>(), an[1]!.GetValue<float>(), 0) : pawn.EyeAngles;
                pawn.Teleport(Vec(a["pos"]), ang, new Vector(0, 0, 0));
                return $"slot {c.Slot}";
            }
            case "strip":
            {
                var c = P(a) ?? throw new Exception("no player");
                c.RemoveWeapons();
                if (a["keep_knife"]?.GetValue<bool>() ?? true) c.GiveNamedItem("weapon_knife");
                return $"slot {c.Slot}";
            }
            case "give":
            {
                var c = P(a) ?? throw new Exception("no player");
                foreach (var it in (JsonArray)a["items"]!) c.GiveNamedItem(it!.GetValue<string>());
                return $"slot {c.Slot}";
            }
            case "set_health":
            {
                var c = P(a) ?? throw new Exception("no player");
                var pawn = SnapshotBuilder.Pawn(c) ?? throw new Exception("no pawn");
                if (a["hp"] is { } hp) { pawn.Health = hp.GetValue<int>(); Utilities.SetStateChanged(pawn, "CBaseEntity", "m_iHealth", 0); }
                if (a["armor"] is { } ar) { pawn.ArmorValue = ar.GetValue<int>(); Utilities.SetStateChanged(pawn, "CCSPlayerPawn", "m_ArmorValue", 0); }
                if (a["helmet"] is { } he && pawn.ItemServices is CCSPlayer_ItemServices isv) { isv.HasHelmet = he.GetValue<bool>(); }
                return $"slot {c.Slot}";
            }
            case "set_money":
            {
                var c = P(a) ?? throw new Exception("no player");
                if (c.InGameMoneyServices != null)
                {
                    c.InGameMoneyServices.Account = a["money"]!.GetValue<int>();
                    Utilities.SetStateChanged(c, "CCSPlayerController", "m_pInGameMoneyServices", 0);
                }
                return $"slot {c.Slot}";
            }
            case "team":
            {
                var c = P(a) ?? throw new Exception("no player");
                c.ChangeTeam(Team(a["team"]?.GetValue<string>()));
                return $"slot {c.Slot}";
            }
            case "respawn":
            {
                var c = P(a) ?? throw new Exception("no player");
                c.Respawn();
                return $"slot {c.Slot}";
            }
            case "freeze":
            {
                var c = P(a) ?? throw new Exception("no player");
                var pawn = SnapshotBuilder.Pawn(c) ?? throw new Exception("no pawn");
                bool on = a["on"]?.GetValue<bool>() ?? true;
                pawn.MoveType = on ? MoveType_t.MOVETYPE_NONE : MoveType_t.MOVETYPE_WALK;
                pawn.ActualMoveType = pawn.MoveType;
                Utilities.SetStateChanged(pawn, "CBaseEntity", "m_MoveType", 0);
                if (on) _frozen.Add(c.Slot); else _frozen.Remove(c.Slot);
                return $"slot {c.Slot} {(on ? "frozen" : "free")}";
            }
            case "msg":
            {
                var text = a["text"]!.GetValue<string>();
                bool center = a["center"]?.GetValue<bool>() ?? false;
                foreach (var p in Utilities.GetPlayers().Where(p => p is { IsValid: true, IsBot: false }))
                    if (center) p.PrintToCenter(text); else p.PrintToChat(" \x04[Phantom]\x01 " + text);
                return text;
            }
            case "end_round":
            {
                var winner = (a["winner"]?.GetValue<string>() ?? "CT").ToUpperInvariant();
                var rules = Utilities.GetGameRules() ?? throw new Exception("no game rules");
                rules.TerminateRound(a["delay"]?.GetValue<float>() ?? 1.0f,
                    winner == "T" ? RoundEndReason.TerroristsWin : RoundEndReason.CTsWin);
                return winner;
            }
            case "change_map":
            {
                var m = a["map"]!.GetValue<string>();
                if (!Server.IsMapValid(m)) throw new Exception($"map {m} not available");
                Server.ExecuteCommand($"changelevel {m}");
                return m;
            }
            default:
                throw new Exception($"unknown op '{op}'");
        }
    }

    private static string DiffName(int d) => d switch { 0 => "easy", 1 => "normal", 2 => "hard", _ => "expert" };
}
