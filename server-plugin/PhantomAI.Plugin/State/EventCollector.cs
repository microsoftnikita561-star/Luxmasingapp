// SPDX-License-Identifier: MIT
using System.Text.Json;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;

namespace PhantomAI.State;

/// <summary>Buffers game events between snapshots as compact JSON objects.</summary>
public sealed class EventCollector
{
    private readonly List<Action<Utf8JsonWriter>> _pending = new();
    private readonly object _lock = new();

    private void Add(Action<Utf8JsonWriter> writer)
    {
        lock (_lock)
        {
            if (_pending.Count < 512) _pending.Add(writer);
        }
    }

    public void Drain(Utf8JsonWriter w)
    {
        List<Action<Utf8JsonWriter>> items;
        lock (_lock)
        {
            items = new List<Action<Utf8JsonWriter>>(_pending);
            _pending.Clear();
        }
        w.WriteStartArray();
        foreach (var it in items) it(w);
        w.WriteEndArray();
    }

    private static (float x, float y, float z)? Pos(CCSPlayerController? c)
    {
        var p = c != null ? SnapshotBuilder.Pawn(c) : null;
        var o = p?.AbsOrigin;
        return o == null ? null : (o.X, o.Y, o.Z);
    }

    private static string Place(CCSPlayerController? c) => (c != null ? SnapshotBuilder.Pawn(c)?.LastPlaceName : null) ?? "";

    private void Emit(string type, CCSPlayerController? who, Action<Utf8JsonWriter>? extra = null)
    {
        int tick = Server.TickCount;
        int slot = who?.Slot ?? -1;
        var pos = Pos(who);
        Add(w =>
        {
            w.WriteStartObject();
            w.WriteString("type", type);
            w.WriteNumber("tick", tick);
            if (slot >= 0) w.WriteNumber("slot", slot);
            if (pos is { } p) { w.WritePropertyName("pos"); SnapshotBuilder.WriteVec(w, p.x, p.y, p.z); }
            extra?.Invoke(w);
            w.WriteEndObject();
        });
    }

    public void PlayerDeath(EventPlayerDeath e)
    {
        var v = e.Userid; var a = e.Attacker;
        string vn = v?.PlayerName ?? "", an = a?.PlayerName ?? "", vp = Place(v), ap = Place(a), wpn = e.Weapon;
        int vs = v?.Slot ?? -1, asl = a?.Slot ?? -1; bool hs = e.Headshot;
        Emit("player_death", null, w =>
        {
            w.WriteNumber("victim", vs); w.WriteNumber("attacker", asl);
            w.WriteString("victim_name", vn); w.WriteString("attacker_name", an);
            w.WriteString("victim_place", vp); w.WriteString("attacker_place", ap);
            w.WriteString("weapon", wpn); w.WriteBoolean("headshot", hs);
        });
    }

    public void PlayerHurt(EventPlayerHurt e)
    {
        int vs = e.Userid?.Slot ?? -1, asl = e.Attacker?.Slot ?? -1, dmg = e.DmgHealth; string wpn = e.Weapon;
        Emit("player_hurt", null, w =>
        {
            w.WriteNumber("victim", vs); w.WriteNumber("attacker", asl);
            w.WriteNumber("damage", dmg); w.WriteString("weapon", wpn);
        });
    }

    public void WeaponFire(EventWeaponFire e)
    {
        string wpn = e.Weapon;
        Emit("weapon_fire", e.Userid, w => w.WriteString("weapon", wpn));
    }

    /// <summary>player_sound carries the game's own audible radius.</summary>
    public void PlayerSound(EventPlayerSound e)
    {
        int radius = e.Radius; bool step = e.Step;
        Emit(step ? "footstep" : "sound", e.Userid, w => w.WriteNumber("radius", radius));
    }

    public void Footstep(EventPlayerFootstep e) => Emit("footstep", e.Userid);
    public void Jump(EventPlayerJump e) => Emit("jump", e.Userid);
    public void Reload(EventWeaponReload e) => Emit("reload", e.Userid);

    public void BombPlanted(EventBombPlanted e, string site)
    {
        Emit("bomb_planted", e.Userid, w => w.WriteString("site", site));
    }

    public void BombBeep(float x, float y, float z)
    {
        int tick = Server.TickCount;
        Add(w =>
        {
            w.WriteStartObject();
            w.WriteString("type", "bomb_beep");
            w.WriteNumber("tick", tick);
            w.WritePropertyName("pos"); SnapshotBuilder.WriteVec(w, x, y, z);
            w.WriteEndObject();
        });
    }

    public void Simple(string type, CCSPlayerController? who = null) => Emit(type, who);
}
