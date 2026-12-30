# SDR listening add-on

Lets the kit's RTL-SDR receive Meshtastic or MeshCore messages, for example when no LoRa radio is connected. **It only receives.** To send, connect a LoRa radio.

- Messages that only the SDR heard are marked on the Messages page, and shared locations appear on the map
- It reads the public channels, and private channels that the kit's own radio is a member of. Other people's private channels and direct messages stay unreadable
- An admin can pass what the SDR hears on one channel to a channel of a connected radio, one way

## What you need

- A kit with the [Messages add-on](../lora-messages/README.md)
- The RTL-SDR receiver that the kit's radio page uses, with an antenna for your region's LoRa frequencies

## Install

While the kit has internet, copy this folder to the kit and run these from inside it:

```sh
bash get-files.sh
sudo bash install.sh
```

`get-files.sh` downloads one exact version of the decoder's source and builds it on the kit. After that, `install.sh` works offline.

Then open **Administration → Links & SDR listening**, choose the network, and select **Start listening**. It uses the frequency of the kit's own radio for that network, so connect that radio at least once. Without one, it can still read MeshCore's public channel.

To remove it: `sudo bash install.sh --undo`.

## Good to know

- The receiver does one job at a time. When someone starts the radio page, LoRa listening pauses, and it continues after they select **Stop receiver**
- It cannot hear Meshtastic and MeshCore at the same time
- It misses some weak signals that a LoRa radio hears

See [validation status](../../docs/validation-status.md) for what was tested.

## Credits and licenses

The files in this folder are MIT licensed. The decoder is [rxx_lora](https://github.com/xdab/rxx_lora) by xdab, licensed GPL-3.0. It is not included here. The installer keeps its source and license next to the built program, in `/opt/kit-mesh/bin`. Keep them there if you give someone a kit with this installed.
