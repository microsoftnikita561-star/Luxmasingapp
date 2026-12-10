// SPDX-License-Identifier: MIT
using System.Text;
using System.Text.Json;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;
using CounterStrikeSharp.API.Modules.Utils;

namespace PhantomAI.State;

/// <summary>
/// Builds the full-truth world snapshot for the brain.  Visibility between
/// players is computed here with engine ray traces (Trace.TraceEndShape)
/// from each observer's eye to several body points of each enemy.  The brain's
/// observation layer decides what each bot may know from it.
/// </summary>
public sealed class SnapshotBuilder
{
    private readonly EventCollector _events;
    private readonly PluginConfig _cfg;
    private readonly TraceOptions _los;
    private int _visTick;
    private List<int[]> _lastVis = new();
    public double LastBuildMs;
    public int LastTraces;

    public SnapshotBuilder(EventCollector events, PluginConfig cfg)
    {
        _events = events;
        _cfg = cfg;
        _los = new TraceOptions
        {
            InteractsWith = Contents.Solid | Contents.BlockLos | Contents.Player | Contents.WorldGeometry,
            InteractsExclude = Contents.Window,
        };
    }

    public static CCSPlayerPawn? Pawn(CCSPlayerController c)
    {
        var h = c.PlayerPawn;
        return h != null && h.IsValid ? h.Value : null;
    }

    public static Vector Eye(CCSPlayerPawn p)
    {
        var o = p.AbsOrigin!;
        float vz = p.ViewOffset != null ? p.ViewOffset.Z : 64f;
        if (vz < 1f) vz = 64f;
        return new Vector(o.X, o.Y, o.Z + vz);
    }

    /// <summary>Mask of enemy body points reachable by an unobstructed ray from observer's eye.</summary>
    public int VisibilityMask(CCSPlayerPawn observer, CCSPlayerPawn target)
    {
        var eye = Eye(observer);
        var o = target.AbsOrigin!;
        float h = target.ViewOffset != null && target.ViewOffset.Z > 1f ? target.ViewOffset.Z : 64f;
        int mask = 0;
        (int bit, float z)[] pts = { (1, h - 2f), (2, h * 0.75f), (4, h * 0.5f), (32, 8f) };
        foreach (var (bit, z) in pts)
        {
            var end = new Vector(o.X, o.Y, o.Z + z);
            LastTraces++;
            var tr = Trace.TraceEndShape(eye, end, observer, _los);
            if (!tr.DidHit() || tr.Fraction > 0.985f)
            {
                mask |= bit;
                continue;
            }
            var hit = tr.HitEntity();
            if (hit != null && hit.Handle == target.Handle) mask |= bit;
        }
        return mask;
    }

    public string Build(GameState gs)
    {
        var t0 = System.Diagnostics.Stopwatch.GetTimestamp();
        LastTraces = 0;
        var players = Utilities.GetPlayers().Where(p => p is { IsValid: true } && !p.IsHLTV).ToList();
        var buf = new MemoryStream(8192);
        using (var w = new Utf8JsonWriter(buf))
        {
            w.WriteStartObject();
            w.WriteString("type", "snapshot");
            w.WriteNumber("tick", Server.TickCount);
            w.WriteNumber("time", Math.Round(Server.CurrentTime, 4));
            w.WriteString("map", Server.MapName);
            gs.WriteRound(w);
            w.WritePropertyName("players");
            w.WriteStartArray();
            foreach (var c in players) WritePlayer(w, c);
            w.WriteEndArray();

            // visibility: recomputed every VisEveryNSnapshots to bound trace cost
            if (_visTick++ % Math.Max(1, _cfg.VisEveryNSnapshots) == 0)
            {
                _lastVis = new List<int[]>();
                var alive = players.Where(p => p.PawnIsAlive && Pawn(p) != null).ToList();
                foreach (var a in alive)
                {
                    var pa = Pawn(a)!;
                    foreach (var b in alive)
                    {
                        if (a.TeamNum == b.TeamNum) continue;
                        var pb = Pawn(b)!;
                        var oa = pa.AbsOrigin!; var ob = pb.AbsOrigin!;
                        float dx = oa.X - ob.X, dy = oa.Y - ob.Y, dz = oa.Z - ob.Z;
                        if (dx * dx + dy * dy + dz * dz > _cfg.MaxVisDistance * _cfg.MaxVisDistance) continue;
                        int m = VisibilityMask(pa, pb);
                        if (m != 0) _lastVis.Add(new[] { a.Slot, b.Slot, m });
                    }
                    // the planted bomb as pseudo-target -1 (for CT bomb knowledge)
                    if (gs.PlantedBomb is { IsValid: true } c4)
                    {
                        var tr = Trace.TraceEndShape(Eye(pa), new Vector(c4.AbsOrigin!.X, c4.AbsOrigin.Y, c4.AbsOrigin.Z + 4), pa, _los);
                        LastTraces++;
                        if (!tr.DidHit() || tr.Fraction > 0.97f) _lastVis.Add(new[] { a.Slot, -1, 1 });
                    }
                }
            }
            w.WritePropertyName("visibility");
            w.WriteStartArray();
            foreach (var v in _lastVis)
            {
                w.WriteStartArray();
                w.WriteNumberValue(v[0]); w.WriteNumberValue(v[1]); w.WriteNumberValue(v[2]);
                w.WriteEndArray();
            }
            w.WriteEndArray();

            w.WritePropertyName("smokes");
            w.WriteStartArray();
            foreach (var s in Utilities.FindAllEntitiesByDesignerName<CSmokeGrenadeProjectile>("smokegrenade_projectile"))
            {
                if (!s.IsValid || !s.DidSmokeEffect) continue;
                var p = s.SmokeDetonationPos;
                w.WriteStartObject();
                w.WritePropertyName("pos");
                WriteVec(w, p.X, p.Y, p.Z);
                w.WriteNumber("started", s.SmokeEffectTickBegin * Server.TickInterval);
                w.WriteEndObject();
            }
            w.WriteEndArray();
            w.WritePropertyName("events");
            _events.Drain(w);
            w.WriteEndObject();
        }
        LastBuildMs = (System.Diagnostics.Stopwatch.GetTimestamp() - t0) * 1000.0 / System.Diagnostics.Stopwatch.Frequency;
        return Encoding.UTF8.GetString(buf.GetBuffer(), 0, (int)buf.Length);
    }

    public static void WriteVec(Utf8JsonWriter w, float x, float y, float z)
    {
        w.WriteStartArray();
        w.WriteNumberValue(Math.Round(x, 2)); w.WriteNumberValue(Math.Round(y, 2)); w.WriteNumberValue(Math.Round(z, 2));
        w.WriteEndArray();
    }

    private static void WritePlayer(Utf8JsonWriter w, CCSPlayerController c)
    {
        var pawn = Pawn(c);
        w.WriteStartObject();
        w.WriteNumber("slot", c.Slot);
        w.WriteString("name", c.PlayerName);
        w.WriteBoolean("is_bot", c.IsBot);
        w.WriteNumber("team", c.TeamNum);
        bool alive = c.PawnIsAlive && pawn != null;
        w.WriteBoolean("alive", alive);
        w.WriteNumber("money", c.InGameMoneyServices?.Account ?? 0);
        if (alive)
        {
            var o = pawn!.AbsOrigin!;
            w.WritePropertyName("pos"); WriteVec(w, o.X, o.Y, o.Z);
            var v = pawn.AbsVelocity;
            w.WritePropertyName("vel"); WriteVec(w, v.X, v.Y, v.Z);
            var a = pawn.EyeAngles;
            w.WriteNumber("pitch", Math.Round(a.X, 3));
            w.WriteNumber("yaw", Math.Round(a.Y, 3));
            float vz = pawn.ViewOffset != null && pawn.ViewOffset.Z > 1f ? pawn.ViewOffset.Z : 64f;
            w.WriteNumber("eye_height", Math.Round(vz, 2));
            w.WriteNumber("health", pawn.Health);
            w.WriteNumber("armor", pawn.ArmorValue);
            var items = pawn.ItemServices as CCSPlayer_ItemServices;
            w.WriteBoolean("helmet", items?.HasHelmet ?? false);
            w.WriteBoolean("has_defuser", items?.HasDefuser ?? false);
            var wpn = pawn.WeaponServices?.ActiveWeapon?.Value;
            w.WriteString("weapon", wpn?.DesignerName ?? "");
            w.WriteNumber("clip", wpn?.Clip1 ?? 0);
            w.WriteNumber("reserve", wpn != null ? wpn.ReserveAmmo[0] : 0);
            w.WriteNumber("flash", Math.Max(0, Math.Round(pawn.BlindUntilTime - Server.CurrentTime, 3)));
            var ms = pawn.MovementServices as CCSPlayer_MovementServices;
            w.WriteBoolean("ducking", ms?.Ducked ?? false);
            w.WriteBoolean("scoped", pawn.IsScoped);
            w.WriteString("place", pawn.LastPlaceName ?? "");
            bool bomb = false;
            w.WritePropertyName("weapons");
            w.WriteStartArray();
            if (pawn.WeaponServices != null)
            {
                foreach (var h in pawn.WeaponServices.MyWeapons)
                {
                    if (h == null || !h.IsValid || h.Value == null) continue;
                    var dn = h.Value.DesignerName;
                    if (dn == "weapon_c4") bomb = true;
                    w.WriteStringValue(dn);
                }
            }
            w.WriteEndArray();
            w.WriteBoolean("has_bomb", bomb);
        }
        w.WriteEndObject();
    }
}
