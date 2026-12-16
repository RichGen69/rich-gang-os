// STANDALONE — not merged into flutter_app; kLabelStyle and imports to be wired on adoption.
//
// LiveAvatarView — completed null-safe version of the pasted snippet.
//
// The paste used:
//   .firstWhere((p) => ..., orElse: () => null)
// on collections of non-nullable element types (remote participants /
// track publications). That does not type-check under null-safe Dart:
// orElse must return the element type, not null. This version rewrites
// both lookups as explicit nullable iteration (for loops over the
// values, returning null when nothing matches), which is null-safe.
//
// On adoption, wire:
//   - package:livekit_client imports to the app's pinned version
//   - kLabelStyle (referenced below) to the app's label text style
//   - this file's location (paste path: lib/avatar/liveavatar_view.dart)
import 'package:flutter/material.dart';
import 'package:livekit_client/livekit_client.dart';

class LiveAvatarView extends StatefulWidget {
  final Room room;
  const LiveAvatarView({super.key, required this.room});

  @override
  State<LiveAvatarView> createState() => _LiveAvatarViewState();
}

class _LiveAvatarViewState extends State<LiveAvatarView> {
  VideoTrack? _avatarTrack;

  @override
  void initState() {
    super.initState();
    widget.room.addListener(_onRoomUpdate);
    _onRoomUpdate();
  }

  /// First remote participant whose identity contains 'liveavatar',
  /// or null if there is none. (Null-safe replacement for firstWhere
  /// with orElse: () => null.)
  Participant? _findAvatarParticipant() {
    for (final participant in widget.room.remoteParticipants.values) {
      if (participant.identity.contains('liveavatar')) {
        return participant;
      }
    }
    return null;
  }

  /// The track of the publication named 'avatar_video', or null.
  Track? _findAvatarTrack(Participant participant) {
    for (final publication in participant.videoTrackPublications.values) {
      if (publication.trackName == 'avatar_video') {
        return publication.track;
      }
    }
    return null;
  }

  void _onRoomUpdate() {
    final Participant? participant = _findAvatarParticipant();
    final Track? track = participant == null
        ? null
        : _findAvatarTrack(participant);

    if (track is VideoTrack && track != _avatarTrack) {
      setState(() => _avatarTrack = track);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_avatarTrack == null) {
      return const Center(
        child: Text('ACQUIRING AVATAR FEED…', style: kLabelStyle),
      );
    }
    return VideoTrackRenderer(_avatarTrack!, fit: VideoViewFit.cover);
  }

  @override
  void dispose() {
    widget.room.removeListener(_onRoomUpdate);
    super.dispose();
  }
}
