// SPDX-License-Identifier: MIT
using System.Numerics;
using System.Text.Json.Nodes;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;
using CounterStrikeSharp.API.Modules.Utils;
using PhantomAI.Contracts;
using PhantomAI.State;
using Vector = CounterStrikeSharp.API.Modules.Utils.Vector;

namespace PhantomAI.Control;

/// <summary>Latest brain command for one bot (parsed from the bridge).</summary>
public sealed class BotCmd
{
    public int Slot;
    public Vector3? MoveTo;
    public string Speed = "run";
    public float? Pitch, Yaw;
    public bool Fire, AltFire, Jump, Crouch, Reload, Use;
    public string? WeaponSlot;
    public string State = "";
    public int ReceivedTick;

    public static BotCmd Parse(JsonObject o)
    {
        var c = new BotCmd { Slot = o["slot"]!.GetValue<int>(), ReceivedTick = Server.TickCount };
        if (o["move_to"] is JsonArray m) c.MoveTo = new Vector3(m[0]!.GetValue<float>(), m[1]!.GetValue<float>(), m[2]!.GetValue<float>());
        c.Speed = o["speed"]?.GetValue<string>() ?? "run";
        if (o["angles"] is JsonArray a) { c.Pitch = a[0]!.GetValue<float>(); c.Yaw = a[1]!.GetValue<float>(); }
        if (o["buttons"] is JsonArray b)
            foreach (var x in b)
                switch (x!.GetValue<string>())
                {
                    case "fire": c.Fire = true; break;
                    case "alt_fire": c.AltFire = true; break;
                    case "jump": c.Jump = true; break;
                    case "crouch": c.Crouch = true; break;
                    case "reload": c.Reload = true; break;
                    case "use": c.Use = true; break;
                }
        c.WeaponSlot = o["weapon_slot"]?.GetValue<string>();
        c.State = o["state"]?.GetValue<string>() ?? "";
        return c;
    }
}

public interface IBotDriver
{
    string Name { get; }
    bool CanFire { get; }
    void Attach(CCSPlayerController c);
    void Detach(CCSPlayerController c);
    void Apply(CCSPlayerController c, CCSPlayerPawn pawn, BotCmd cmd, QAngle angles);
}

/// <summary>Full input through an IPhantomInputBackend (e.g. the Bot-Controller adapter).</summary>
public sealed class BackendDriver : IBotDriver
{
    private readonly IPhantomInputBackend _b;
    public BackendDriver(IPhantomInputBackend b) => _b = b;
    public string Name => "backend:" + _b.Name;
    public bool CanFire => true;
    public const float MaxMove = 450f; // engine full-key move value

    public void Attach(CCSPlayerController c) { _b.TakeControl(c.Slot); _b.LockAim(c.Slot, true); }
    public void Detach(CCSPlayerController c) { _b.Stop(c.Slot); _b.LockAim(c.Slot, false); _b.ReleaseControl(c.Slot); }

    public void Apply(CCSPlayerController c, CCSPlayerPawn pawn, BotCmd cmd, QAngle angles)
    {
        pawn.Teleport(null, angles, null);
        var o = pawn.AbsOrigin!;
        var vel = pawn.AbsVelocity;
        float yaw = angles.Y * MathF.PI / 180f;
        var fwd = new Vector2(MathF.Cos(yaw), MathF.Sin(yaw));
        var left = new Vector2(-fwd.Y, fwd.X);
        Vector2 want = Vector2.Zero;
        if (cmd.MoveTo is { } t && cmd.Speed != "stop")
        {
            var d = new Vector2(t.X - o.X, t.Y - o.Y);
            if (d.Length() > 8f) want = Vector2.Normalize(d);
        }
        else if (cmd.Speed == "stop")
        {
            // counter-strafe: tap the opposite direction until nearly stopped
            var v = new Vector2(vel.X, vel.Y);
            if (v.Length() > 40f) want = -Vector2.Normalize(v);
        }
        _b.SetMovement(c.Slot, Vector2.Dot(want, fwd) * MaxMove, Vector2.Dot(want, left) * MaxMove);
        ulong btn = 0;
        if (cmd.Fire) btn |= (ulong)PlayerButtons.Attack;
        if (cmd.AltFire) btn |= (ulong)PlayerButtons.Attack2;
        if (cmd.Jump) btn |= (ulong)PlayerButtons.Jump;
        if (cmd.Crouch || cmd.Speed == "crouch") btn |= (ulong)PlayerButtons.Duck;
        if (cmd.Reload) btn |= (ulong)PlayerButtons.Reload;
        if (cmd.Use) btn |= (ulong)PlayerButtons.Use;
        if (cmd.Speed == "walk") btn |= (ulong)PlayerButtons.Speed; // shift-walk
        _b.SetButtons(c.Slot, btn, 0);
    }
}

/// <summary>Writes CBot input fields each tick.  Only selected if phantom_probe proved it works.</summary>
public sealed class FieldDriver : IBotDriver
{
    public string Name => "fields";
    public bool CanFire { get; set; }
    public void Attach(CCSPlayerController c) { }
    public void Detach(CCSPlayerController c) { }

    public void Apply(CCSPlayerController c, CCSPlayerPawn pawn, BotCmd cmd, QAngle angles)
    {
        var bot = pawn.Bot;
        if (bot == null) return;
        pawn.Teleport(null, angles, null);
        var o = pawn.AbsOrigin!;
        float fwdS = 0, leftS = 0;
        if (cmd.MoveTo is { } t && cmd.Speed != "stop")
        {
            float yaw = angles.Y * MathF.PI / 180f;
            var d = new Vector2(t.X - o.X, t.Y - o.Y);
            if (d.Length() > 8f)
            {
                d = Vector2.Normalize(d);
                float sp = cmd.Speed == "walk" ? 130f : 250f;
                fwdS = (d.X * MathF.Cos(yaw) + d.Y * MathF.Sin(yaw)) * sp;
                leftS = (-d.X * MathF.Sin(yaw) + d.Y * MathF.Cos(yaw)) * sp;
            }
        }
        bot.ForwardSpeed = fwdS;
        bot.LeftSpeed = leftS;
        ulong btn = 0;
        if (cmd.Fire) btn |= (ulong)PlayerButtons.Attack;
        if (cmd.Crouch) btn |= (ulong)PlayerButtons.Duck;
        if (cmd.Jump) btn |= (ulong)PlayerButtons.Jump;
        if (cmd.Reload) btn |= (ulong)PlayerButtons.Reload;
        if (cmd.Use) btn |= (ulong)PlayerButtons.Use;
        bot.ButtonFlags = btn;
        bot.IsCrouching = cmd.Crouch;
    }
}

/// <summary>
/// Robust fallback: the plugin moves the bot itself with an acceleration-limited
/// velocity and snaps to the nav mesh.  Native AI keeps control of firing
/// (cannot inject attacks without a backend), see ARCHITECTURE.md.
/// </summary>
public sealed class KinematicDriver : IBotDriver
{
    public string Name => "kinematic";
    public bool CanFire => false;
    private readonly Dictionary<int, Vector3> _vel = new();
    public float Accel = 1100f;

    public void Attach(CCSPlayerController c) => _vel[c.Slot] = Vector3.Zero;
    public void Detach(CCSPlayerController c) => _vel.Remove(c.Slot);

    public void Apply(CCSPlayerController c, CCSPlayerPawn pawn, BotCmd cmd, QAngle angles)
    {
        float dt = Server.TickInterval;
        var o = pawn.AbsOrigin!;
        var pos = new Vector3(o.X, o.Y, o.Z);
        _vel.TryGetValue(c.Slot, out var v);
        float vmax = cmd.Speed switch { "walk" => 130f, "crouch" => 85f, "stop" => 0f, _ => 230f };
        if (cmd.Crouch) vmax = Math.Min(vmax, 85f);
        var want = Vector3.Zero;
        if (cmd.MoveTo is { } t && vmax > 0)
        {
            var d = new Vector3(t.X - pos.X, t.Y - pos.Y, 0);
            if (d.Length() > 4f) want = Vector3.Normalize(d) * vmax;
        }
        var dv = want - v;
        float step = Accel * dt;
        if (dv.Length() > step) dv = Vector3.Normalize(dv) * step;
        v += dv;
        var next = pos + v * dt;
        var area = CCSNavArea.GetClosestNavArea(new Vector(next.X, next.Y, next.Z + 16f), 96f);
        if (area != null)
        {
            var cp = area.GetClosestPoint(new Vector(next.X, next.Y, next.Z));
            if (MathF.Abs(cp.X - next.X) < 24f && MathF.Abs(cp.Y - next.Y) < 24f) next = new Vector3(next.X, next.Y, cp.Z);
            else { next = pos; v = Vector3.Zero; }
        }
        _vel[c.Slot] = v;
        pawn.Teleport(next, new Vector3(angles.X, angles.Y, 0), v);
    }
}

/// <summary>Applies the latest brain command to every controlled bot on every tick.</summary>
public sealed class BotExecutor
{
    public readonly Dictionary<int, BotCmd> Latest = new();
    private readonly Dictionary<int, (float p, float y)> _prevAngles = new();
    private readonly HashSet<int> _attached = new();
    public IBotDriver Driver;
    public bool Enabled = true;
    public int StaleTicks = 32;

    public BotExecutor(IBotDriver driver) => Driver = driver;

    public void SetDriver(IBotDriver d)
    {
        foreach (var slot in _attached.ToList())
        {
            var c = Utilities.GetPlayerFromSlot(slot);
            if (c != null && c.IsValid) Driver.Detach(c);
        }
        _attached.Clear();
        Driver = d;
    }

    public void Release(int slot)
    {
        var c = Utilities.GetPlayerFromSlot(slot);
        if (_attached.Remove(slot) && c != null && c.IsValid) Driver.Detach(c);
        Latest.Remove(slot);
    }

    public void OnCommands(JsonArray bots)
    {
        foreach (var n in bots)
            if (n is JsonObject o)
            {
                var c = BotCmd.Parse(o);
                Latest[c.Slot] = c;
            }
    }

    public void Tick()
    {
        if (!Enabled) return;
        int now = Server.TickCount;
        foreach (var (slot, cmd) in Latest)
        {
            var c = Utilities.GetPlayerFromSlot(slot);
            if (c == null || !c.IsValid || !c.IsBot || !c.PawnIsAlive) continue;
            var pawn = SnapshotBuilder.Pawn(c);
            if (pawn == null) continue;
            if (now - cmd.ReceivedTick > StaleTicks) continue; // brain silent: leave bot alone
            if (_attached.Add(slot)) Driver.Attach(c);
            var cur = pawn.EyeAngles;
            float tp = cmd.Pitch ?? cur.X, ty = cmd.Yaw ?? cur.Y;
            // commands arrive at ~32 Hz, ticks run at 64 Hz: interpolate halfway
            _prevAngles.TryGetValue(slot, out var prev);
            if (prev == default) prev = (cur.X, cur.Y);
            float dy = ((ty - prev.y + 540f) % 360f) - 180f;
            var ang = new QAngle(prev.p + (tp - prev.p) * 0.5f, prev.y + dy * 0.5f, 0);
            _prevAngles[slot] = (ang.X, ang.Y);
            Driver.Apply(c, pawn, cmd, ang);
        }
    }
}
