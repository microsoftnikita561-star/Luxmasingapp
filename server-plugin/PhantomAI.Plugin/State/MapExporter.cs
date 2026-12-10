// SPDX-License-Identifier: MIT
using System.Text;
using System.Text.Json;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;

namespace PhantomAI.State;

/// <summary>
/// Exports map knowledge straight from the running game: nav areas
/// (CCSNavArea.GetAllNavAreas), spawn points (info_player_terrorist /
/// info_player_counterterrorist) and bomb target volumes (func_bomb_target).
/// The brain merges this with place names (awpy callouts or demo labels).
/// </summary>
public static class MapExporter
{
    public static string Export()
    {
        var buf = new MemoryStream(1 << 20);
        using (var w = new Utf8JsonWriter(buf))
        {
            w.WriteStartObject();
            w.WriteString("type", "nav_export");
            w.WriteString("map", Server.MapName);
            w.WriteString("source", "in-game CCSNavArea export");
            w.WritePropertyName("areas");
            w.WriteStartArray();
            foreach (var a in CCSNavArea.GetAllNavAreas())
            {
                w.WriteStartObject();
                w.WriteNumber("id", a.Id);
                w.WritePropertyName("min"); SnapshotBuilder.WriteVec(w, a.Min.X, a.Min.Y, a.Min.Z);
                w.WritePropertyName("max"); SnapshotBuilder.WriteVec(w, a.Max.X, a.Max.Y, a.Max.Z);
                w.WriteString("place", "");
                w.WriteEndObject();
            }
            w.WriteEndArray();
            WriteSpawns(w, "spawns_t", "info_player_terrorist");
            WriteSpawns(w, "spawns_ct", "info_player_counterterrorist");
            w.WritePropertyName("bombsites");
            w.WriteStartObject();
            int i = 0;
            foreach (var t in Utilities.FindAllEntitiesByDesignerName<CBaseModelEntity>("func_bomb_target"))
            {
                if (!t.IsValid || t.Collision == null || t.AbsOrigin == null) continue;
                var o = t.AbsOrigin;
                var mn = t.Collision.Mins; var mx = t.Collision.Maxs;
                w.WritePropertyName(i == 0 ? "A" : i == 1 ? "B" : $"S{i}");
                w.WriteStartArray();
                SnapshotBuilder.WriteVec(w, o.X + mn.X, o.Y + mn.Y, o.Z + mn.Z);
                SnapshotBuilder.WriteVec(w, o.X + mx.X, o.Y + mx.Y, o.Z + mx.Z);
                w.WriteEndArray();
                i++;
            }
            w.WriteEndObject();
            w.WriteEndObject();
        }
        return Encoding.UTF8.GetString(buf.GetBuffer(), 0, (int)buf.Length);
    }

    private static void WriteSpawns(Utf8JsonWriter w, string key, string cls)
    {
        w.WritePropertyName(key);
        w.WriteStartArray();
        foreach (var s in Utilities.FindAllEntitiesByDesignerName<CBaseEntity>(cls))
        {
            if (!s.IsValid || s.AbsOrigin == null) continue;
            SnapshotBuilder.WriteVec(w, s.AbsOrigin.X, s.AbsOrigin.Y, s.AbsOrigin.Z);
        }
        w.WriteEndArray();
    }
}
