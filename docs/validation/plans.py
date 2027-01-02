"""The content of the validation plans. build.py turns it into printable pages and the worksheet, so they always name the same tests.

A test: (number, title, minutes, [steps], [expected], fails if, afterwards)"""

LEVELS = [
    ("Source inspection", "Someone read the code. Nothing ran."),
    ("Simulated test", "The code ran automatically, with pretend radios, drives and services."),
    ("Planned physical test", "Described here. Not done yet."),
    ("Completed physical test", "Done on real hardware, with a date, a name and a result in the worksheet."),
    ("Unverified", "Nobody has checked it in any way."),
]

EQUIPMENT = [
    ("For every physical test", [
        ("1", "Raspberry Pi 5 marked TEST, not the one in your kit", "needed"),
        ("2", "NVMe or USB SSD marked TEST, with room for everything you restore. Nothing on them may matter", "needed"),
        ("1", "microSD card, 32 GB or more, marked TEST", "needed"),
        ("2", "USB drives, exFAT, each large enough for a full backup, marked TEST-BACKUP 1 and 2", "needed"),
        ("1", "Small USB drive (16 to 32 GB), to run out of space on purpose", "needed"),
        ("1", "Official 27 W supply, screen, keyboard and mouse", "needed"),
        ("1", "Switched power strip, to cut the power without touching the Pi", "needed"),
        ("1", "Roll of bright tape and a marker, to label everything that may be erased", "needed"),
        ("1", "Phone with a stopwatch and camera", "needed"),
        ("1", "Inline DC power meter that counts Wh, rated above the kit's largest current", "needed for endurance"),
        ("1", "Thermometer for the room and the inside of the case", "needed for endurance"),
        ("1", "Spare Pi 5 cooling fan or the kit's fan, wired as in the kit", "better"),
    ]),
    ("Field test, smallest set", [
        ("2", "Survival Kits. One can be the TEST Pi", "needed"),
        ("3", "Meshtastic radios: one on each kit and one for a person. Same region and LoRa speed", "needed"),
        ("2", "MeshCore radios: one on a kit and one for a person", "needed"),
        ("1", "RTL-SDR with an antenna for the band, on kit A", "needed"),
        ("2", "Phones, or a phone and a tablet, with the Meshtastic and MeshCore apps", "needed"),
        ("6", "Antennas for the right band, one on each radio before it gets power", "needed"),
    ]),
    ("Field test, better set", [
        ("3", "Survival Kits, so messages travel through a middle one", "better"),
        ("6", "Meshtastic radios, two of them both named John", "better"),
        ("4", "MeshCore radios, two of them both named John", "better"),
        ("2", "RTL-SDR, on two kits", "better"),
        ("4", "Phones and tablets, Android and iPhone", "better"),
        ("2", "OpenMANET nodes", "optional"),
        ("1", "Second SDR or spectrum viewer that only watches the band", "better"),
        ("4", "Handheld voice radios or phones, so testers can talk without the mesh", "better"),
    ]),
]

PREPARE = [
    "Read the plan for the test once, all of it, before you start.",
    "Use the same kit version on every kit. Write the version down: Kit Administration, Backup, updates & power.",
    "Make a full backup and a configuration backup of your real kit. Check that both say they are complete. Disconnect them and put them away.",
    "Take your real kit's drive out, or leave the real kit switched off in another room, for every test marked ERASES.",
    "Label every TEST drive. Write its size and serial number in the worksheet. Compare them on the screen before you erase anything: lsblk -o NAME,SIZE,MODEL,SERIAL,TRAN",
    "Only use made-up people, made-up messages and a made-up password on test drives.",
    "Write down the password of each test backup, and keep it apart from the drive.",
    "Set all clocks, or note how far off each one is.",
    "Agree on a word that stops the test at once. Everyone may say it.",
]

RECOVERY = [
    ("R1", "The source is good", 45, [
        "On the kit that you will copy, open Backup, updates & power and select Check now.",
        "Make a full backup to TEST-BACKUP 1. Write down its size and how long it took.",
        "Send three made-up messages, make one made-up account and one pinned post. Write them down. Then make a configuration backup on TEST-BACKUP 2."],
        ["The offline installer says Ready, not only On the kit or Checked.", "The full backup ends without a warning.", "Both files have today's date."],
        "The page says Checked or On the kit, or the backup ends with a warning.", "Keep both drives. R2 to R17 use copies of them."),
    ("R2", "Complete recovery onto an empty drive (ERASES a TEST drive)", 150, [
        "Put only the TEST drive in the TEST Pi. No other drive is connected.",
        "Follow START-HERE.html from TEST-BACKUP 1, step by step. Do not use anything you know by heart. Note every place where you had to guess.",
        "Restart when it says DONE. Then do the whole check after recovery, V1 to V22."],
        ["The installer ends with DONE and no error.", "The made-up messages, account and post from before the configuration backup are there.", "V1 to V22 pass."],
        "Any step needs help that the page does not give, or anything from R1 is missing without being named.", "Erase the TEST drive and start again. Your real kit was not involved."),
    ("R3", "Recovery on another Raspberry Pi 5", 45, [
        "Take the drive of R2 out and put it in a second Pi 5, or do R2 again there.",
        "Start it. Look at Linked kits on another kit that has the same linking code."],
        ["It starts without changes.", "It counts as a new kit in the list of the other kits. The old entry becomes out of reach.", "Messages that both kits had are not shown twice."],
        "It does not start, or its new messages do not reach the other kit.", "Put the drive back in the first Pi."),
    ("R4", "Nothing but the cached files: no network at all (ERASES a TEST drive)", 120, [
        "Unplug Ethernet. Do not enter a Wi-Fi password. Keep phones with a hotspot switched off.",
        "Do R2 again with the other TEST drive.",
        "In a terminal, before and after: ip route. Photograph both."],
        ["ip route shows no default route, before and after.", "The installer never waits for the internet and ends with DONE."],
        "Any package or file is missing.", "Write down the name of the missing part. Refresh the offline installer on the source kit, then repeat."),
    ("R5", "Everything that can be restored came back", 60, [
        "Compare with your notes of R1: accounts and what each may do, messages, private channels, radio settings, networks, alerts.",
        "Open three map areas at street level, play three videos to the end, and open ten Wikipedia articles, five of them with pictures.",
        "In a terminal: cd to the folder 4-maps-videos-library on TEST-BACKUP 1, then sudo kit-care content ."],
        ["All are there.", "The last command copies nothing and says how many files it checked."],
        "Anything is missing and no message named it.", "Repeat the command of the last step: it copies only what is missing or different."),
    ("R6", "Start from a cloned drive, with the original unplugged (ERASES a TEST drive)", 120, [
        "On the source kit, use Clone this kit on the TEST drive. Compare model and serial number before you confirm.",
        "Shut down. Take the original drive out of the Pi and put it in another room.",
        "Start the Pi from the clone. In a terminal: findmnt /",
        "Do V1 to V22. Then look at Linked kits on another kit."],
        ["findmnt names the clone.", "V1 to V22 pass.", "The clone has its own identity for linked kits. A made-up \"Safe\" from the clone and one from the original both arrive on a third kit."],
        "It starts only with the original connected, or one of the two \"Safe\" is missing.", "Put the original back in. It was not changed. Never run both on one network longer than this test needs."),
    ("R7", "The file system and the databases are sound", 30, [
        "After R2 and R6, shut down. Connect the drive by USB to another Linux computer, without mounting it.",
        "sudo fsck.ext4 -fn /dev/sdX2 and sudo fsck.vfat -n /dev/sdX1, with the letter of the TEST drive.",
        "Back in the Pi: sudo dmesg | grep -iE \"i/o error|ext4-fs error|nvme.*timeout\"",
        "sudo python3 -c \"import sqlite3,glob; [print(f, sqlite3.connect(f).execute('PRAGMA integrity_check').fetchone()[0]) for f in glob.glob('/var/lib/kit-*/*.sqlite3')]\""],
        ["fsck finds nothing to repair.", "dmesg prints nothing.", "Every database says ok."],
        "Any other answer.", "Replace the TEST drive and repeat. If it happens again, it is not the drive: stop and report it."),
    ("R8", "The power goes during a restore", 90, [
        "Use the TEST Pi of R2. Start sudo kit-care restore with a configuration backup.",
        "Cut the power at the switched strip. Do it ten times in all: three times while it unpacks, four times in the first two seconds after the services stop, three times while it checks.",
        "After each start, open Backup, updates & power and read the message. Check the newest made-up message and one sign-in."],
        ["Each time, all of the old data or all of the new data is there, never some of each.", "The page says what happened.", "The next restore works."],
        "Data of both is mixed, a service does not start, or the page says it worked when it did not.", "sudo kit-care undo with the folder that the page names. If that fails, do R2 again."),
    ("R9", "The power goes while it goes back to the old data", 60, [
        "Finish a restore. Then start sudo kit-care undo with the folder it named.",
        "Cut the power within the first two seconds. Do it five times in all.",
        "After each start, look at the same things as in R8."],
        ["All data is from one side.", "Starting undo again does no harm."],
        "As in R8.", "Do R2 again."),
    ("R10", "Damaged installation media and damaged backups", 60, [
        "Work on a copy of TEST-BACKUP 1. In a copy of 2-install, change one byte of a package without changing its size: printf 'X' | dd of=FILE bs=1 seek=5000 conv=notrunc",
        "Start the installer from there.",
        "Do the same to a copy of the .gpg file, and restore it. Then to one map file, and run kit-care content."],
        ["The installer names the damaged part and stops before it changes the system.", "The restore refuses and says that nothing was changed.", "content leaves the damaged file out, names it, and copies the rest."],
        "Anything damaged is installed, or is reported as fine.", "Delete the damaged copies so nobody uses them later."),
    ("R11", "Not enough room", 45, [
        "Make a full backup to the small USB drive.",
        "On the TEST Pi, fill the drive until about 1 GB is free: fallocate -l SIZE ~/filler. Then restore a configuration backup, and run kit-care content with a large map.",
        "Delete ~/filler and repeat both."],
        ["Each one stops before it changes anything and says how much room it needs.", "With room again, both work."],
        "It stops halfway without saying so, or the old data is damaged.", "rm ~/filler"),
    ("R12", "The USB drive or the network share goes away", 60, [
        "Start a full backup to TEST-BACKUP 2. Pull the drive out after about a third.",
        "Connect it again. Restore from it: the last complete backup must still work.",
        "Start the same backup again and let it finish.",
        "Do the same with a network share, and unplug the share's network cable."],
        ["The page says that the connection was lost.", "The last complete backup still restores.", "The second try goes on where it stopped."],
        "The page says done, or the last complete backup cannot be used.", "Use TEST-BACKUP 1."),
    ("R13", "The backup before the last one", 60, [
        "Change one shared file on the source kit, then make the full backup again in the same place and cut it off halfway.",
        "Restore from it with kit-care content.",
        "Also install with the folder 2-install.previous."],
        ["content says that it uses the last complete backup, and the shared file is the old one.", "The older installer works too."],
        "Old and new files are mixed without a message.", "Make the full backup again."),
    ("R14", "Ten cold starts", 90, [
        "Shut down from Kit Administration. Wait for two minutes with no power. Start.",
        "Do it ten times. Twice, cut the power instead of shutting down. Twice, start it without any network, and twice without the radios.",
        "Each time, write down how long it takes until the home page opens on a phone, and the output of systemctl --failed"],
        ["Ten of ten starts work.", "The home page opens within 3 minutes.", "No failed services, except for equipment that you unplugged or a network drive that is not there."],
        "One start of ten fails.", "Save the log first: journalctl -b > boot.txt"),
    ("R15", "A person who never saw the kit", 180, [
        "Give someone the TEST Pi, a TEST drive, TEST-BACKUP 1 and the password. Say only: \"Make this work. The instructions are on the drive.\"",
        "Sit next to them and say nothing. Write down every question, every wrong turn and the time.",
        "You may stop them only if something real could be erased or someone could get hurt."],
        ["They reach a working home page within 4 hours without help.", "They can say whether all data came back, from what the screen told them."],
        "They need help once, or they believe it worked when it did not.", "Change the instructions, not the person. Then repeat with someone else."),
    ("R16", "Older backup, newer kit", 45, [
        "Restore a configuration backup that an earlier version made, if you have one. Use a copy.",
        "Link this kit with one that still runs the earlier version."],
        ["Messages, accounts and channels are there.", "Both kits exchange messages. Some MeshCore messages can show twice. None is missing."],
        "A message is missing, or a service does not start.", "sudo kit-care undo with the folder that the restore named."),
    ("R17", "The readiness page tells the truth", 30, [
        "On the TEST Pi, rename one package in the offline installer's folder and select Check now.",
        "Put it back and check again. Then look at the page with no internet."],
        ["It says what is missing, and not Ready.", "After you put it back, it says Ready again, also without internet."],
        "It says Ready with a part missing.", "Select Refresh when there is internet."),
]

VERIFY = [
    ("V1", "Home page", "Opens on the kit's screen and on a phone"),
    ("V2", "Administration", "Sign-in works, a wrong password is refused, and every page in the list opens"),
    ("V3", "Accounts", "A basic account opens only what it may"),
    ("V4", "GPS", "Kit Health shows a fix under open sky within 15 minutes"),
    ("V5", "PPS", "Kit Health names PPS as the clock. chronyc sources marks PPS with a star"),
    ("V6", "Offline maps", "Three areas open at street level with the network unplugged"),
    ("V7", "Terrain", "Hills and contour lines show in an area that has them"),
    ("V8", "Wikipedia", "Ten searches find the right article"),
    ("V9", "Video", "Three videos play to the end, and you can jump in them"),
    ("V10", "SDR", "An FM or weather station is heard, and the waterfall moves"),
    ("V11", "Meshtastic", "A test message goes out and comes in on a private test channel"),
    ("V12", "MeshCore", "The same with a MeshCore radio"),
    ("V13", "Message board", "An old post is there, and a new one shows on a second device"),
    ("V14", "Bot", "ping and wiki water are answered on a private channel, and not on a public one"),
    ("V15", "Kit's Wi-Fi", "A phone joins with the printed code and gets an address"),
    ("V16", "Names on its Wi-Fi", "The kit's name opens the home page from that phone, with mobile data off"),
    ("V17", "Fan", "Goes on and off at the temperatures you set"),
    ("V18", "Temperature", "Below 80 °C after 30 minutes of video and map use. vcgencmd get_throttled says 0x0"),
    ("V19", "Low power mode", "Turns on and off, lasts through a restart, and messages still arrive"),
    ("V20", "Backup page", "Shows the right date of the last backup"),
    ("V21", "Ready for an emergency", "Says Ready after Check now, without internet"),
    ("V22", "Services", "systemctl --failed lists nothing that you cannot explain"),
]

TOPOLOGY = """                 about 50 m or more apart
   [Kit A]  ------ network between kits ------  [Kit B]  ------  [Kit C]
   Meshtastic A    (Ethernet, Wi-Fi or          Meshtastic B     Meshtastic C
   MeshCore A       OpenMANET)                  MeshCore B       (better set)
   SDR                                          (better set)
      )))                                           (((
   Person 1: Meshtastic "John"                  Person 2: Meshtastic "John"
   Person 3: MeshCore "Dee"                     Person 4: MeshCore "Dee"
   Phones and tablets are on each kit's own Wi-Fi."""

RULES = [
    "Before you send anything, look up the rules for your country: band, highest power with your antenna, and how long you may send. In the United States that is FCC Part 15. In Europe, parts of the 868 MHz band allow only 1 % or 10 % of each hour.",
    "Set the right region on every radio. Do not change it to get more power or another band.",
    "Never give a radio power without its antenna.",
    "Use one private Meshtastic channel and one private MeshCore channel, made for this test and deleted afterwards. Do not use a public channel, except in F13, where nothing is sent on it.",
    "Use the lowest power that works, and the distances in this plan. Watch the channel for ten minutes first. If it is more than 25 % busy, wait or move.",
    "Keep each radio below 10 % of its time sending. Radios show this themselves.",
    "Every message starts with TEST, or with !! TEST where the plan needs an important one. Never write a real place, name or emergency.",
    "If someone uses the channel for something real, stop at once.",
    "Never jam or disturb a signal on purpose. To lose a message, move away, switch a radio off, or put it in a closed metal box.",
]

FIELD = [
    ("F1", "Direct and group messages", 40, ["Send 20 numbered group messages from each kit and each person, at least 15 s apart.", "Send 10 direct messages between each pair of people."],
        ["At least 95 % of the group messages and all direct messages that say delivered arrive.", "Half of them within 10 s, 95 % within 60 s."], "More are lost, or one says delivered that never arrived.", "Move closer and repeat, to tell radio range from a fault."),
    ("F2", "One message, several receivers", 30, ["Person 1 sends 20 numbered messages where the SDR, radio A and radio B all hear them.", "Do the same with MeshCore."],
        ["Each kit shows each message once.", "Each message raises one alert on each kit."], "More than 1 of 100 shows twice, or any message is missing.", "Note the time. Save both kits' lists of messages."),
    ("F3", "Between Meshtastic and MeshCore, both ways", 30, ["Link the two test channels on kit A.", "Send 10 numbered messages from each side."],
        ["All arrive on the other side with [MT] or [MC] and the writer's name.", "None goes to another channel."], "One is missing and the kit does not say so.", "Remove the link."),
    ("F4", "No loops", 30, ["Link the same two channels on kit A and on kit B. Turn on kit linking and the SDR link too.", "Send one message from each side. Then send nothing for 15 minutes and watch the channel."],
        ["Each message is sent on by radio at most once by each kit.", "After two minutes, the kits send nothing more."], "A message that was already passed on is sent again.", "Switch the kits' radios off at once. Remove the links."),
    ("F5", "Two people called John", 30, ["Persons 1 and 2 both name their radio John. At an agreed second both send TEST Safe.", "Each sends it again twice, a minute apart.", "Do the same with two MeshCore radios with the same name.", "Restart one MeshCore radio without a phone, so its clock is not set, and repeat."],
        ["All 6 Meshtastic check-ins show on every kit.", "All MeshCore check-ins show that were not sent in the same second."], "One check-in is missing. This is the most important failure of the whole plan.", "Save the databases of all kits before you do anything else."),
    ("F6", "Important messages and power cuts", 45, ["Switch radio B off. Send !! TEST help through the link on kit A.", "Cut kit A's power. Wait for two minutes, start it, then switch radio B on.", "Repeat five times. Twice, cut the power in the second when the message goes out."],
        ["Each important message arrives at least once, or the kit says that it could not be confirmed."], "One disappears without a word.", "Save the log: journalctl -u kit-mesh -b -1"),
    ("F7", "No answer, and a limited number of tries", 40, ["Send an important message to a channel where no other radio is in reach.", "Watch for 20 minutes."],
        ["It is sent 3 times and no more, with about 1 and 5 minutes between.", "The page says that no radio confirmed it, and never that it was delivered."], "A fourth try, or it says delivered.", "None."),
    ("F8", "Radios that come and go", 30, ["Unplug each radio for 1, 5 and 15 minutes. Send messages meanwhile.", "Move one from USB to Wi-Fi or Bluetooth."],
        ["The page shows within 2 minutes that the radio is gone.", "It is back within 3 minutes after you plug it in, without a restart.", "The kit says which messages were not sent."], "A restart is needed, or the page shows a radio that is not there.", "Restart only kit-mesh, and write that down."),
    ("F9", "A full queue, and messages that are too old", 390, ["Switch radio B off. Person 1 sends 7 important messages, one a minute. Three other people send 5 each. Then a fifth person sends one.", "Leave it for more than 6 hours."],
        ["The sixth from one person, and the 21st in all, are refused with a message.", "After 6 hours the rest are reported as not passed on.", "Nothing is sent when the radio comes back later."], "A message is dropped without a word.", "Switch radio B on."),
    ("F10", "Kits that were apart", 90, ["Disconnect the network between the kits for an hour. Each kit gets 50 numbered messages, some of them the same.", "Connect them again. With three kits, connect A with B, then B with C."],
        ["Within 5 minutes after the last connection, all kits have all messages.", "None that both heard shows twice."], "One is missing after 15 minutes.", "Save the lists of all kits."),
    ("F11", "Places and waypoints", 40, ["Share places from two phones and two radios. Walk 300 m.", "Send a waypoint from Meshtastic and a place from MeshCore."],
        ["Each place shows on both kits within its interval plus 2 minutes.", "No place reaches a channel that was not ticked."], "A place shows where it should not.", "Stop sharing at once."),
    ("F12", "Several people ask the bot", 30, ["Four people ask for different Wikipedia topics within 10 s, and then write more twice."],
        ["Each gets their own topic and its next part.", "The first answer comes within 60 s on a quiet channel."], "Someone gets another person's answer.", "None."),
    ("F13", "Guests and channel codes", 30, ["On a guest phone, open Messages without a code, with a wrong code, and with the right one.", "Look for the private channel, direct messages and administration each time. Send nothing on the public channel."],
        ["Without the code, no private message, name or place shows.", "Too many wrong codes lock the phone out for a while."], "Anything private shows.", "Change the code and the channel's key."),
    ("F14", "Alerts", 30, ["Lock the phones. Let the kit's screen go to sleep.", "Send one normal and one important message."],
        ["The kit's screen wakes and shows both.", "Each phone that chose alerts gets one alert within 30 s."], "No alert, or more than one.", "Check the phone's battery settings, then repeat."),
    ("F15", "Two people want the SDR", 30, ["Let the SDR listen on LoRa. A second person starts the radio page.", "Then lock the receiver and try again."],
        ["Everyone who uses it is told.", "LoRa listening goes on after the radio is turned off.", "With the lock, the second person is refused with a reason."], "The receiver hangs and needs to be unplugged.", "Unplug the SDR only after both pages are stopped."),
    ("F16", "A bad connection, and long without internet", 480, ["Disconnect the network between the kits for 2 minutes out of every 10, for an hour.", "Then leave all kits without internet overnight."],
        ["As F10.", "All pages open in the morning, and the clocks are less than 1 s apart if both have GPS."], "As F10.", "None."),
    ("F17", "Clocks that differ", 40, ["Take GPS and network time away from kit B. Set its clock 3 hours back, then 2 days ahead.", "Send the same MeshCore message where both kits hear it, and 10 others."],
        ["No message is missing. Some can show twice, because the kit does not trust a time that differs by more than an hour.", "Times on kit A stay right."], "A message is missing.", "Give kit B its time sources back."),
    ("F18", "Low power mode while people talk", 60, ["Turn on low power mode on kit B. Repeat F1, F5 and F6 once.", "Write down the power before and after."],
        ["The same results as before.", "Less power than before."], "A message is lost that arrived in normal mode.", "Turn low power mode off."),
]

LIMITS = [
    ("Lost check-ins without a message", "0", "All of F5, F6 and F10, every kit"),
    ("Different messages taken for one", "0", "All tests"),
    ("Delivery in reach", "95 % or more", "F1, at least 200 messages"),
    ("Time to arrive", "Half within 10 s, 95 % within 60 s", "F1, on a channel less than 25 % busy"),
    ("Shown twice, same kit version", "1 of 100 or fewer", "F2 and F10"),
    ("Shown twice, different versions or clocks", "Counted, no limit", "R16 and F17"),
    ("Sent again by mistake", "0", "F4"),
    ("Radio back after unplugging", "3 minutes or less", "F8"),
    ("Kits have the same messages again", "All, within 5 minutes", "F10"),
    ("Kit works after a power cut", "3 minutes or less", "R14"),
    ("Memory", "Grows less than 50 MB in 24 hours after the first hour", "E2"),
    ("Storage", "Grows less than 200 MB a day, without uploads and recordings", "E2 and E3"),
    ("Processor", "Below 80 °C, and never throttled", "All endurance tests"),
]

ENDURANCE = [
    ("E1", "2 hours, everything once", 120, ["Start the log, see below.", "Use each part of the kit for ten minutes: maps, Wikipedia, video on two devices, radio, messages, board, bot.", "Write down the power when idle, with each part, and with low power mode."],
        ["No service restarts by itself.", "All numbers stay inside the limits."], "A restart, or a limit is passed.", "Fix it before you start E2."),
    ("E2", "24 hours alone", 1440, ["Leave it alone with its radios, GPS and SDR on. One radio sends a numbered TEST message every 30 minutes."],
        ["47 or more of 48 messages arrive.", "GPS has a fix for 95 % of the time, under open sky.", "No service restarts by itself."], "As expected results are missed.", "Save the log and journalctl -b."),
    ("E3", "72 hours, mixed use", 4320, ["As E2. Three times a day, do a round of E1 with two or more people.", "Once a day, unplug one radio and the network, and cut the power once.", "Once, make a configuration backup."],
        ["Everything comes back each time without help.", "No data is lost."], "Someone has to repair something.", "Write down exactly what was done."),
    ("E4", "7 days without any network", 10080, ["Disconnect the internet on all kits. Use them as if it were real, on the power source that you would really have.", "Once a day, look at the clock against a phone that was set on day 0."],
        ["Everything works on day 7 as on day 1.", "With GPS, the clock is off by less than 1 s.", "Nothing waits for the internet."], "A part stops working without internet.", "None."),
    ("E5", "30 days (optional)", 43200, ["Put the kit where it would be used. Look at it once a week, and otherwise only use it.", "At the end, do R7 and V1 to V22."],
        ["No repair was needed.", "The growth of storage, times twelve, leaves the drive less than 80 % full after a year."], "As expected results are missed.", "Make a full backup before you change anything."),
]

MEASURE = [
    ("Power of the whole kit", "Inline DC meter between the battery and the kit. The number in Kit Health covers only the Pi board."),
    ("Battery runtime", "Full battery, no charger. Run until the kit turns itself off or the meter shows the battery's lowest safe voltage. Divide the Wh that the meter counted by the hours. Never run a lithium battery lower than its maker allows, and never leave it alone while it charges in a test."),
    ("Temperature, memory, storage, GPS, restarts", "kit-log.sh writes them once a minute. It only reads."),
    ("Messages", "Numbered TEST messages. Count what is missing on each kit."),
    ("The room", "Write down the temperature of the room three times a day."),
]

RISKS = [
    ("1", "No recovery on real hardware has been done with this version", "High", "R2, R4 and R15 before anybody depends on the kit"),
    ("2", "A power cut during a real restore was only simulated", "High", "R8 and R9"),
    ("3", "Linked kits, same names and important messages were never tested with several real radios", "High", "F5, F6 and F10"),
    ("4", "A cloned drive was never started without the original", "High", "R6"),
    ("5", "Two MeshCore radios with the same name that send the same words in the same second look exactly the same. MeshCore gives no way to tell them apart, and drops one itself", "Medium", "Give every MeshCore radio its own name. F5 measures it"),
    ("6", "A MeshCore radio with the same name as another could appear at its place on the map, because places carry only a name there", "Medium", "Own names. Do not rely on a MeshCore place alone"),
    ("7", "A MeshCore radio without a set clock: its messages are never joined between kits, so they show twice", "Low", "Connect it to a phone once after each restart"),
    ("8", "Kits with an older version can still join two people with the same name, on their own side", "Medium", "Update all linked kits"),
    ("9", "Battery runtime, heat in the closed case and weeks of use were not measured", "Medium", "E1 to E4"),
    ("10", "OpenMANET was tested only with a pretend node", "Medium", "F10 with real nodes"),
    ("11", "An important message can be sent twice after a power cut in the wrong second", "Low", "On purpose: twice is better than never"),
]

READY = [
    ("Code", ["All automatic tests pass on the version that will be released.", "An installation over the last version, a second one on top, and a removal were rehearsed.", "The change log and the guide describe the version."]),
    ("Recovery", ["R1, R2, R4, R6, R7 and R8 passed on this version.", "R15 passed with a person who never saw the kit.", "A full backup and a configuration backup are stored away from the kit, and the password apart from them."]),
    ("Radios", ["F1 to F8 and F10 passed with at least the smallest set.", "No check-in was lost, in any test.", "The region and power of every radio were checked against local rules."]),
    ("Endurance", ["E1 and E2 passed. E3 passed before the kit is called field-ready.", "The battery runtime was measured, not worked out."]),
    ("People", ["Everybody who depends on the kit knows a second way to call for help.", "A printed page with the kit's address, Wi-Fi code and first steps is in the case."]),
    ("Decision", ["Every failed test is fixed and repeated, or listed as a known limit in the release notes.", "One named person has read the worksheet and signed it."]),
]
