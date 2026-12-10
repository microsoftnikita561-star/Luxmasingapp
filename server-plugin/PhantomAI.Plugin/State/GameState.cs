// SPDX-License-Identifier: MIT
using System.Text.Json;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;

namespace PhantomAI.State;

/// <summary>Round phase, timers, score and bomb state from game rules + events.</summary>
public sealed class GameState
{
    public string Phase = "warmup"; // warmup|freeze|live|over
    public int RoundNumber;
    public int ScoreT, ScoreCT;
    public CPlantedC4? PlantedBomb;
    public string BombSite = "";
    public bool BombDefused, BombExploded;

    private static CCSGameRules? Rules()
    {
        try { return Utilities.GetGameRules(); } catch { return null; }
    }

    public void OnRoundStart()
    {
        Phase = "freeze";
        PlantedBomb = null;
        BombSite = "";
        BombDefused = BombExploded = false;
        var r = Rules();
        if (r != null) RoundNumber = r.TotalRoundsPlayed + 1;
        else RoundNumber++;
    }

    public void OnFreezeEnd() => Phase = "live";

    public void OnRoundEnd(int winner)
    {
        Phase = "over";
        if (winner == 2) ScoreT++;
        else if (winner == 3) ScoreCT++;
    }

    /// <summary>EventBombPlanted.Site is an entity index, so the site letter comes from CPlantedC4.BombSite.</summary>
    public void OnBombPlanted()
    {
        PlantedBomb = Utilities.FindAllEntitiesByDesignerName<CPlantedC4>("planted_c4").FirstOrDefault();
        BombSite = SiteFromEntity();
    }

    private string SiteFromEntity() => PlantedBomb is { IsValid: true } b ? (b.BombSite == 0 ? "A" : "B") : "";

    public void Refresh()
    {
        var r = Rules();
        if (r == null) return;
        if (r.WarmupPeriod) Phase = "warmup";
        else if (r.FreezePeriod) Phase = "freeze";
        else if (Phase is "warmup" or "freeze") Phase = "live";
    }

    public float TimeLeft()
    {
        var r = Rules();
        if (PlantedBomb is { IsValid: true } c4 && !BombDefused)
            return Math.Max(0f, c4.C4Blow - Server.CurrentTime);
        if (r == null) return 0f;
        return Math.Max(0f, r.RoundStartTime + r.RoundTime - Server.CurrentTime);
    }

    public void WriteRound(Utf8JsonWriter w)
    {
        Refresh();
        var r = Rules();
        w.WritePropertyName("round");
        w.WriteStartObject();
        w.WriteString("phase", Phase);
        w.WriteNumber("time_left", Math.Round(TimeLeft(), 3));
        w.WriteNumber("number", RoundNumber);
        w.WriteNumber("score_t", ScoreT);
        w.WriteNumber("score_ct", ScoreCT);
        w.WritePropertyName("bomb");
        w.WriteStartObject();
        string state = "carried";
        if (BombDefused) state = "defused";
        else if (BombExploded) state = "exploded";
        else if (PlantedBomb is { IsValid: true }) state = "planted";
        else if (r != null && r.BombDropped) state = "dropped";
        w.WriteString("state", state);
        if (state == "planted" && PlantedBomb!.AbsOrigin is { } p)
        {
            w.WritePropertyName("pos");
            SnapshotBuilder.WriteVec(w, p.X, p.Y, p.Z);
            w.WriteString("site", BombSite);
        }
        else if (state == "dropped")
        {
            var c4 = Utilities.FindAllEntitiesByDesignerName<CBaseEntity>("weapon_c4").FirstOrDefault(e => e.IsValid);
            if (c4?.AbsOrigin is { } d)
            {
                w.WritePropertyName("pos");
                SnapshotBuilder.WriteVec(w, d.X, d.Y, d.Z);
            }
        }
        w.WriteEndObject();
        w.WriteEndObject();
    }
}
