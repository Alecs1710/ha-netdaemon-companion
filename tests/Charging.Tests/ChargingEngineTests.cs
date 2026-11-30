using Charging.Core;

namespace Charging.Core.Tests;

public class ChargingEngineTests
{
    private static readonly TimeSpan Min = TimeSpan.FromMinutes(1);

    /// <summary>Plug on, phone plugged in and charging: the phone is attributed to the plug.</summary>
    private static Scenario ChargingPhone(double battery = 70, double limit = 80, bool fullWhenLeaving = false)
    {
        var s = new Scenario().Plug("cama", on: true, power: 0);
        s.Tick();
        s.Advance(Min);
        s.SetPower("cama", 10);
        s.Device("gt7", battery, onCharger: true, limit: limit, fullWhenLeaving: fullWhenLeaving);
        s.Tick();
        return s;
    }

    [Fact]
    public void Assigns_device_that_starts_charging_and_cuts_at_limit()
    {
        var s = ChargingPhone();
        Assert.Equal("gt7", s.Assigned("cama"));
        Assert.Equal(StatusText.Charging("gt7"), s.Status("cama"));

        s.Advance(Min);
        s.SetBattery("gt7", 80);
        var cmd = Assert.Single(s.Tick());
        Assert.Equal(CommandKind.TurnOff, cmd.Kind);
        Assert.Equal(StatusText.Full("gt7"), s.Status("cama"));
    }

    [Fact]
    public void Full_plug_is_not_rearmed_on_a_timer_only_after_hysteresis()
    {
        // Old blueprint bug: the plug was re-energised every hour even with the battery still near the limit.
        var s = ChargingPhone();
        s.Advance(Min);
        s.SetBattery("gt7", 80);
        s.Tick();
        s.SetOnCharger("gt7", false);

        var issued = s.Run(TimeSpan.FromHours(6), () => s.SetBattery("gt7", 75));
        Assert.Empty(issued);
        Assert.Equal(StatusText.Full("gt7"), s.Status("cama"));

        s.SetBattery("gt7", 60); // 80 - 20 hysteresis
        s.Advance(Min);
        var cmd = Assert.Single(s.Tick());
        Assert.Equal(CommandKind.TurnOn, cmd.Kind);
        Assert.Equal(StatusText.Charging("gt7"), s.Status("cama"));
    }

    [Fact]
    public void Rearm_waits_for_cooldown_even_below_hysteresis()
    {
        var s = ChargingPhone();
        s.Advance(Min);
        s.SetBattery("gt7", 80);
        s.Tick();
        s.SetOnCharger("gt7", false);
        s.SetBattery("gt7", 50);

        Assert.Empty(s.Run(TimeSpan.FromMinutes(14)));
        Assert.Contains(s.Run(TimeSpan.FromMinutes(2)), c => c.Kind == CommandKind.TurnOn);
    }

    [Fact]
    public void Idle_plug_is_cut_and_then_probed_so_it_never_stays_off()
    {
        // Old blueprint bug (enchufe María): once off as "Dispositivo Externo"/"Suspension", nothing turned it on again.
        var s = new Scenario().Plug("maria", on: true, power: 0);
        s.Tick();

        var off = s.Run(TimeSpan.FromMinutes(16));
        Assert.Equal(CommandKind.TurnOff, Assert.Single(off).Kind);
        Assert.Equal(StatusText.Suspended, s.Status("maria"));
        Assert.False(s.P("maria").IsOn);

        var probe = s.Run(TimeSpan.FromMinutes(60));
        Assert.Equal(CommandKind.TurnOn, Assert.Single(probe).Kind);

        // Something was plugged in while it was off: it now draws power and the plug stays on.
        s.SetPower("maria", 45);
        Assert.Empty(s.Run(TimeSpan.FromMinutes(60)));
        Assert.Equal(StatusText.External, s.Status("maria"));
    }

    [Fact]
    public void Probe_finds_a_phone_plugged_while_the_plug_was_off()
    {
        var s = new Scenario().Plug("mesa", on: false).Device("magicpad", 40, onCharger: false);
        s.Tick();

        s.Run(TimeSpan.FromMinutes(60));
        Assert.True(s.P("mesa").IsOn);

        s.Advance(Min);
        s.SetPower("mesa", 18);
        s.SetOnCharger("magicpad", true);
        s.Tick();
        Assert.Equal("magicpad", s.Assigned("mesa"));
    }

    [Fact]
    public void Laptop_on_powerline_is_detected_like_any_device()
    {
        // Old blueprint bug: the Legion reports "Online"/"Offline" instead of "charging", so it was never detected.
        Assert.True(Readings.OnCharger("Online", ["Online"]));
        Assert.False(Readings.OnCharger("Offline", ["Online"]));
        Assert.Null(Readings.OnCharger("unavailable", ["Online"]));

        var s = new Scenario().Plug("portatil", on: true, power: 0);
        s.Tick();
        s.Advance(Min);
        s.SetPower("portatil", 65);
        s.Device("legion", 70, onCharger: Readings.OnCharger("Online", ["Online"]));
        s.Tick();
        Assert.Equal("legion", s.Assigned("portatil"));

        s.Advance(Min);
        s.SetBattery("legion", 80);
        Assert.Equal(CommandKind.TurnOff, Assert.Single(s.Tick()).Kind);
    }

    [Fact]
    public void Leaving_home_rearms_a_full_device_and_charges_it_to_100()
    {
        // Old blueprint bug: departure mode could not take some devices to 100 % (missing helpers).
        var s = ChargingPhone(fullWhenLeaving: true);
        s.Advance(Min);
        s.SetBattery("gt7", 80);
        s.Tick();
        s.SetOnCharger("gt7", false);
        s.Run(TimeSpan.FromMinutes(20));
        Assert.False(s.P("cama").IsOn);

        s.LeavingHome = true;
        s.Advance(Min);
        Assert.Equal(CommandKind.TurnOn, Assert.Single(s.Tick()).Kind);

        s.Advance(Min);
        s.SetPower("cama", 10);
        s.SetOnCharger("gt7", true);
        s.SetBattery("gt7", 90);
        Assert.Empty(s.Tick());
        Assert.Equal(StatusText.Charging("gt7"), s.Status("cama"));

        s.Advance(Min);
        s.SetBattery("gt7", 100);
        Assert.Equal(CommandKind.TurnOff, Assert.Single(s.Tick()).Kind);
    }

    [Fact]
    public void Leaving_home_does_not_affect_devices_without_the_flag()
    {
        var s = ChargingPhone(fullWhenLeaving: false);
        s.LeavingHome = true;
        s.Advance(Min);
        s.SetBattery("gt7", 80);
        Assert.Equal(CommandKind.TurnOff, Assert.Single(s.Tick()).Kind);
    }

    [Fact]
    public void Leaving_home_ends_while_charging_past_the_normal_limit_cuts_the_plug()
    {
        var s = ChargingPhone(battery: 70, fullWhenLeaving: true);
        s.LeavingHome = true;
        s.Advance(Min);
        s.SetBattery("gt7", 85);
        Assert.Empty(s.Tick());

        s.LeavingHome = false;
        s.Advance(Min);
        Assert.Equal(CommandKind.TurnOff, Assert.Single(s.Tick()).Kind);
    }

    [Fact]
    public void Known_device_trickle_charging_is_not_cut_as_idle()
    {
        var s = ChargingPhone(battery: 50);
        s.SetPower("cama", 0.2);
        Assert.Empty(s.Run(TimeSpan.FromMinutes(45)));
        Assert.Equal(StatusText.Charging("gt7"), s.Status("cama"));
    }

    [Fact]
    public void Unplugged_device_is_released_and_plug_then_goes_idle()
    {
        var s = ChargingPhone(battery: 50);
        s.Advance(Min);
        s.SetOnCharger("gt7", false);
        s.SetPower("cama", 0);
        s.Tick();
        Assert.Null(s.Assigned("cama"));

        Assert.Equal(CommandKind.TurnOff, Assert.Single(s.Run(TimeSpan.FromMinutes(16))).Kind);
    }

    [Fact]
    public void Manual_switch_off_by_the_user_is_respected_for_the_cooldown()
    {
        var s = ChargingPhone(battery: 50);
        s.Advance(Min);
        s.SetSwitch("cama", false);
        s.SetPower("cama", 0);
        s.SetOnCharger("gt7", false);
        Assert.Empty(s.Tick());

        Assert.Empty(s.Run(TimeSpan.FromMinutes(59)));
        Assert.Contains(s.Run(TimeSpan.FromMinutes(2)), c => c.Kind == CommandKind.TurnOn);
    }

    [Fact]
    public void Manual_switch_on_by_the_user_starts_a_new_session()
    {
        var s = new Scenario().Plug("tablet", on: false).Device("magicpad", 30);
        s.Tick();
        s.Advance(Min);

        s.SetSwitch("tablet", true);
        s.SetPower("tablet", 15);
        s.SetOnCharger("magicpad", true);
        Assert.Empty(s.Tick());
        Assert.Equal("magicpad", s.Assigned("tablet"));
    }

    [Fact]
    public void Manual_mode_never_touches_the_plug()
    {
        var s = new Scenario().Plug("mesa", on: false, mode: PlugMode.Manual).Device("gt7", 10);
        s.Tick();
        Assert.Empty(s.Run(TimeSpan.FromHours(5)));
        Assert.Equal(StatusText.Manual, s.Status("mesa"));

        s.SetSwitch("mesa", true);
        s.SetPower("mesa", 0);
        Assert.Empty(s.Run(TimeSpan.FromHours(1)));
    }

    [Fact]
    public void Workstation_mode_keeps_the_plug_on()
    {
        var s = new Scenario().Plug("portatil", on: false, mode: PlugMode.Workstation);
        Assert.Equal(CommandKind.TurnOn, Assert.Single(s.Tick()).Kind);
        Assert.Empty(s.Run(TimeSpan.FromHours(2)));
        Assert.Equal(StatusText.Workstation, s.Status("portatil"));
    }

    [Fact]
    public void Unavailable_plug_gets_no_commands()
    {
        var s = new Scenario().Plug("maria", on: null);
        Assert.Empty(s.Run(TimeSpan.FromHours(3)));
        Assert.Equal(StatusText.Unavailable, s.Status("maria"));
    }

    [Fact]
    public void Command_is_not_repeated_while_waiting_for_ha_to_apply_it()
    {
        var s = ChargingPhone();
        s.SetBattery("gt7", 80);

        s.Advance(TimeSpan.FromSeconds(5));
        Assert.Single(s.Tick(apply: false));
        s.Advance(TimeSpan.FromSeconds(5));
        Assert.Empty(s.Tick(apply: false));
        s.Advance(TimeSpan.FromSeconds(5));
        Assert.Empty(s.Tick(apply: false));
        Assert.Equal(StatusText.Full("gt7"), s.Status("cama"));
    }

    [Fact]
    public void A_device_is_attributed_to_only_one_plug()
    {
        var s = new Scenario().Plug("mesa", on: true).Plug("cama", on: true);
        s.Tick();
        s.Advance(Min);
        s.SetPower("mesa", 10);
        s.SetPower("cama", 10);
        s.Device("gt7", 50, onCharger: true);
        s.Tick();

        var owners = new[] { s.Assigned("mesa"), s.Assigned("cama") }.Count(a => a == "gt7");
        Assert.Equal(1, owners);
    }

    [Fact]
    public void Device_already_charging_elsewhere_before_the_session_is_not_attributed()
    {
        var s = new Scenario().Device("watch", 50, onCharger: true).Plug("mesa", on: false);
        s.Tick();
        s.Advance(TimeSpan.FromMinutes(30));
        s.SetSwitch("mesa", true);
        s.SetPower("mesa", 10);
        s.Tick();
        Assert.Null(s.Assigned("mesa"));
        Assert.Equal(StatusText.External, s.Status("mesa"));
    }

    [Theory]
    [InlineData("Carga Inteligente", PlugMode.SmartCharge)]
    [InlineData("Estacion de Trabajo", PlugMode.Workstation)]
    [InlineData("Estación de Trabajo", PlugMode.Workstation)]
    [InlineData("Manual", PlugMode.Manual)]
    [InlineData("unavailable", PlugMode.Manual)]
    [InlineData(null, PlugMode.Manual)]
    public void Mode_parsing_defaults_to_manual(string? state, PlugMode expected) =>
        Assert.Equal(expected, Readings.Mode(state));
}

public class ChargingExplanationTests
{
    private static readonly TimeSpan Min = TimeSpan.FromMinutes(1);

    [Fact]
    public void Idle_plug_explains_when_it_will_be_checked_again()
    {
        // The question that took an hour of logs before: "why is María's plug still off?"
        var s = new Scenario().Plug("maria", on: true, power: 0);
        s.Tick();
        s.Run(TimeSpan.FromMinutes(16)); // cut at 12:15 after 15 idle minutes

        var why = s.Last.Explanations["maria"];
        Assert.Contains("Apagado por reposo desde las 12:15", why);
        Assert.Contains("a las 13:15", why);
    }

    [Fact]
    public void Full_plug_explains_its_rearm_threshold()
    {
        var s = new Scenario().Plug("cama", on: true, power: 0);
        s.Tick();
        s.Advance(Min);
        s.SetPower("cama", 10);
        s.Device("gt7", 79, onCharger: true);
        s.Tick();
        s.Advance(Min);
        s.SetBattery("gt7", 80);
        s.Tick();

        Assert.Contains("baje a 60%", s.Last.Explanations["cama"]);
    }

    [Fact]
    public void Explanations_do_not_change_every_tick_so_traces_stay_small()
    {
        var s = new Scenario().Plug("maria", on: true, power: 0);
        s.Tick();
        var seen = new HashSet<string>();
        for (var i = 0; i < 70; i++)
        {
            s.Advance(Min);
            s.Tick();
            seen.Add(s.Last.Explanations["maria"]);
        }

        // Off-idle, probe, idle again: a handful of distinct texts over 70 minutes, not one per minute.
        Assert.InRange(seen.Count, 1, 4);
    }

    [Theory]
    [InlineData(PlugMode.Manual, "Modo manual")]
    [InlineData(PlugMode.Workstation, "Estacion de trabajo")]
    public void Non_smart_modes_say_why_nothing_happens(PlugMode mode, string expected)
    {
        var s = new Scenario().Plug("mesa", on: true, mode: mode);
        s.Tick();
        Assert.Contains(expected, s.Last.Explanations["mesa"]);
    }
}
