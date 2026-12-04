import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class Image:
    shape = (1, 64, 96, 3)

    def __getitem__(self, key):
        return self


class Output:
    def __init__(self, *args, **kwargs):
        self.args = args


def load_node():
    modules = {}
    for name in ["folder_paths", "nodes", "comfy_api", "comfy_api.latest", "comfy_extras", "comfy_extras.nodes_minimax_h3"]:
        modules[name] = ModuleType(name)
    modules["nodes"].LoadImage = Mock()
    modules["comfy_extras.nodes_custom_sampler"] = SimpleNamespace(SamplerCustomAdvanced=object)
    modules["comfy_api.latest"].ComfyExtension = object
    modules["comfy_api.latest"].io = SimpleNamespace(ComfyNode=object, NodeOutput=Output)
    native = modules["comfy_extras.nodes_minimax_h3"]
    for name in ["MiniMaxH3AddGuide", "MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo"]:
        setattr(native, name, SimpleNamespace(execute=Mock()))
    native.align_frame_count = lambda count: count
    spec = importlib.util.spec_from_file_location("h3_role_test", Path(__file__).resolve().parents[1] / "__init__.py")
    node = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(Path(__file__).resolve().parents[3]), *sys.path]):
        spec.loader.exec_module(node)
    return node


node = load_node()


class RoleRoutingTests(unittest.TestCase):
    def test_independent_cut_and_camera_options(self):
        for mode in (node.TEXT_MODE, node.REFERENCE_MODE, "pov"):
            for shot in node.CUT_OPTIONS:
                for camera in node.CAMERA_OPTIONS:
                    with self.subTest(mode=mode,shot=shot,camera=camera):
                        self.run_node(node.H3DirectPOVConditioning, mode=mode, pov=mode=="pov",
                                      shot_mode=shot, camera_mode=camera)
                        if mode == node.REFERENCE_MODE:
                            text = node.MiniMaxH3ReferenceToVideo.execute.call_args.kwargs["prompt"]
                        else:
                            text = node.MiniMaxH3ImageToVideo.execute.call_args.args[2]
                        self.assertEqual(node.CONTINUOUS_TEXT in text, shot == node.CONTINUOUS)
                        self.assertEqual("camera depth fixed" in text, camera == node.CAMERA_OPTIONS[1])
                        self.assertEqual(node.LOCKED_CAMERA_TEXT in text, camera == node.CAMERA_OPTIONS[2])
                        if shot == node.NO_DIRECTION:
                            self.assertNotIn("unrequested cut", text)

    def setUp(self):
        self.images = {name: Image() for name in ["first.png", "person.png", "background.png"]}
        node.LoadImage.reset_mock()
        node.LoadImage.return_value.load_image.side_effect = lambda name: (self.images[name], None)
        for name in ["MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo"]:
            getattr(node, name).execute.reset_mock()
            getattr(node, name).execute.return_value = Output("positive", "latent")
        node.MiniMaxH3AddGuide.execute.reset_mock()
        node.MiniMaxH3AddGuide.execute.return_value = Output("guided")
        self.path_patch = patch.object(node, "reference_path")
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)

    def run_node(self, cls=node.H3DirectVideoConditioning, **changes):
        inputs = dict(clip=object(), vae=object(), prompt="The subject walks.", mode=node.REFERENCE_MODE,
                      image="first.png", first_frame=True, person=True, background=True,
                      person_image="person.png", background_image="background.png",
                      aspect_ratio=node.AUTO_RATIO, scale=0.5, seconds=5, ref_image_size="match")
        inputs.update(changes)
        return cls.execute(**inputs)

    def test_pov_uses_only_first_frame_and_releases_ending(self):
        result = self.run_node(node.H3DirectPOVConditioning, pov=True, mode=node.TEXT_MODE,
                               first_frame=False, last_frame=True, last_frame_image="missing.png")
        call = node.MiniMaxH3ImageToVideo.execute.call_args
        self.assertIs(call.kwargs["first_frame"], self.images["first.png"])
        self.assertIsNone(call.kwargs["last_frame"])
        self.assertTrue(call.args[2].startswith("mpov, first-person perspective pov video"))
        self.assertIn(node.SINGLE_SHOT_TEXT, call.args[2])
        self.assertNotIn("final 1.5 seconds", call.args[2])
        self.assertNotIn(node.LOCKED_CAMERA_TEXT, call.args[2])
        self.assertTrue(call.args[2].endswith("The subject walks."))
        self.assertEqual(result.args[5], 1)
        node.MiniMaxH3ReferenceToVideo.execute.assert_not_called()

    def test_pov_off_preserves_existing_route_and_prompt(self):
        previous = self.run_node()
        result = self.run_node(node.H3DirectPOVConditioning, pov=False)
        self.assertEqual(result.args[:5], previous.args)
        self.assertEqual(result.args[5], 0)

    def test_pov_requires_opening_image_even_in_text_mode(self):
        with self.assertRaisesRegex(ValueError, "첫 프레임"):
            self.run_node(node.H3DirectPOVConditioning, pov=True, mode=node.TEXT_MODE, image=node.NO_IMAGE)

    def test_three_distinct_files_reach_native_references_and_first_frame_guide(self):
        result = self.run_node()
        refs = node.MiniMaxH3ReferenceToVideo.execute.call_args.kwargs["ref_images"]
        # Soft refs are identity/environment only; start image is AddGuide, not a soft Picture.
        self.assertEqual(list(refs.values()), [self.images["person.png"], self.images["background.png"]])
        guide = node.MiniMaxH3AddGuide.execute.call_args.kwargs
        self.assertIs(guide["image"], self.images["first.png"])
        self.assertEqual(guide["frame_idx"], 0)
        self.assertEqual(result.args[2], 1)
        prompt = result.args[3]
        self.assertIn("OPENING LOCK", prompt)
        self.assertIn("same location, lighting, wardrobe", prompt)
        self.assertIn("<Picture 1> only as the person", prompt)
        self.assertIn("<Picture 2> only as the background", prompt)
        self.assertTrue(prompt.endswith("The subject walks."))

    def test_without_first_frame_ordinals_shift_and_no_guide_is_added(self):
        result = self.run_node(first_frame=False)
        refs = node.MiniMaxH3ReferenceToVideo.execute.call_args.kwargs["ref_images"]
        self.assertEqual(list(refs.values()), [self.images["person.png"], self.images["background.png"]])
        self.assertIn("<Picture 1> only as the person", result.args[3])
        self.assertIn("<Picture 2> only as the background", result.args[3])
        node.MiniMaxH3AddGuide.execute.assert_not_called()

    def test_first_frame_only_keeps_fl2va_path(self):
        result = self.run_node(person=False, background=False)
        self.assertEqual(result.args[2], 0)
        self.assertIs(node.MiniMaxH3ImageToVideo.execute.call_args.kwargs["first_frame"], self.images["first.png"])
        node.MiniMaxH3ReferenceToVideo.execute.assert_not_called()

    def test_text_mode_ignores_all_images(self):
        result = self.run_node(mode=node.TEXT_MODE)
        node.LoadImage.assert_not_called()
        self.assertIn(node.SINGLE_SHOT_TEXT, result.args[3])
        self.assertTrue(result.args[3].endswith("The subject walks."))
        self.assertEqual(node.MiniMaxH3ImageToVideo.execute.call_args.args[2], result.args[3])

    def test_enabled_role_requires_its_own_attachment(self):
        with self.assertRaisesRegex(ValueError, "person"):
            self.run_node(person_image=node.NO_IMAGE)

    def test_action_pacing_reaches_native_prompt_once_on_every_route(self):
        for seconds in (5, 7.5, 15):
            for mode,person,pov in [(node.TEXT_MODE,False,False),(node.REFERENCE_MODE,False,False),
                                    (node.REFERENCE_MODE,True,False),(node.REFERENCE_MODE,False,True)]:
                with self.subTest(seconds=seconds,mode=mode,person=person,pov=pov):
                    result=self.run_node(mode=mode,person=person,background=False,pov=pov,seconds=seconds)
                    encoder=node.MiniMaxH3ReferenceToVideo if person else node.MiniMaxH3ImageToVideo
                    call=encoder.execute.call_args
                    effective=call.kwargs["prompt"] if person else call.args[2]
                    self.assertEqual(effective,result.args[3])
                    self.assertEqual(effective.count(f"within this {seconds}-second segment"),1)
                    self.assertIn("without unnecessary hesitation",effective)

    def test_first_and_last_use_native_fl2va_endpoints(self):
        last = Image()
        self.images["last.png"] = last
        result = self.run_node(person=False, background=False, last_frame=True, last_frame_image="last.png")
        call = node.MiniMaxH3ImageToVideo.execute.call_args.kwargs
        self.assertIs(call["first_frame"], self.images["first.png"])
        self.assertIs(call["last_frame"], last)
        self.assertEqual(result.args[2], 0)

    def test_four_references_use_distinct_endpoint_guides(self):
        last = Image()
        self.images["last.png"] = last
        result = self.run_node(last_frame=True, last_frame_image="last.png")
        refs = node.MiniMaxH3ReferenceToVideo.execute.call_args.kwargs["ref_images"]
        self.assertEqual(list(refs.values()), [self.images["person.png"], self.images["background.png"]])
        calls = node.MiniMaxH3AddGuide.execute.call_args_list
        self.assertEqual([call.kwargs["frame_idx"] for call in calls], [0, -1])
        self.assertIs(calls[0].kwargs["image"], self.images["first.png"])
        self.assertIs(calls[-1].kwargs["image"], last)
        self.assertIn("OPENING LOCK", result.args[3])
        self.assertIn("ENDING LOCK", result.args[3])
        self.assertIn("<Picture 1> only as the person", result.args[3])
        self.assertIn("<Picture 2> only as the background", result.args[3])

    def test_last_only_does_not_lock_the_starting_frame(self):
        last = Image()
        self.images["last.png"] = last
        self.run_node(first_frame=False, person=False, background=False, last_frame=True, last_frame_image="last.png")
        call = node.MiniMaxH3ImageToVideo.execute.call_args.kwargs
        self.assertIsNone(call["first_frame"])
        self.assertIs(call["last_frame"], last)

    def test_default_applies_to_every_reference_route(self):
        self.images["last.png"] = Image()
        for person, background in [(False, False), (True, False), (False, True), (True, True)]:
            with self.subTest(person=person, background=background):
                result = self.run_node(person=person, background=background, last_frame=True, last_frame_image="last.png")
                self.assertIn(node.SINGLE_SHOT_TEXT, result.args[3])
                self.assertIn("Reserve the final 1.5 seconds", result.args[3])
                self.assertIn("Reach the last-frame reference composition before the closing beat", result.args[3])
                call = node.MiniMaxH3ReferenceToVideo.execute.call_args if person or background else node.MiniMaxH3ImageToVideo.execute.call_args
                actual = call.kwargs["prompt"] if person or background else call.args[2]
                self.assertEqual(actual, result.args[3])

    def test_explicit_cut_request_preserves_shot_structure_with_last_frame(self):
        self.images["last.png"] = Image()
        prompt = "Shot 1: walking. Shot 2: cut to a close-up."
        result = self.run_node(prompt=prompt, last_frame=True, last_frame_image="last.png")
        self.assertNotIn(node.SINGLE_SHOT_TEXT, result.args[3])
        self.assertNotIn("continuous physically plausible motion", result.args[3])
        self.assertIn("ENDING LOCK", result.args[3])
        self.assertTrue(result.args[3].endswith(prompt))

    def test_ending_margin_also_reaches_text_encoder_when_cuts_are_allowed(self):
        prompt = "Cut to a close-up as the subject finishes waving."
        result = self.run_node(mode=node.TEXT_MODE, prompt=prompt, seconds=10)
        actual = node.MiniMaxH3ImageToVideo.execute.call_args.args[2]
        self.assertEqual(actual, result.args[3])
        self.assertIn("complete the requested actions and spoken lines by approximately 8.50 seconds", actual)
        self.assertIn("Reserve the final 1.5 seconds", actual)
        self.assertNotIn(node.SINGLE_SHOT_TEXT, actual)
        self.assertNotIn("Reach the last-frame reference composition", actual)
        self.assertTrue(actual.endswith(prompt))

    def test_ending_margin_does_not_extend_the_generated_clip(self):
        result = self.run_node(mode=node.TEXT_MODE, seconds=5)
        call = node.MiniMaxH3ImageToVideo.execute.call_args
        self.assertEqual(call.args[5], 120)
        self.assertIn("by approximately 3.50 seconds", result.args[3])
        self.assertIn("included in the total duration, not extra footage", result.args[3])

    def test_camera_modes_reach_both_native_encoders(self):
        for mode in [node.TEXT_MODE, node.REFERENCE_MODE]:
            for camera in [node.LOCK_CAMERA, node.ALLOW_CAMERA, node.FOLLOW_CAMERA]:
                result = self.run_node(mode=mode, camera_mode=camera)
                prompt = result.args[3]
                self.assertEqual(node.LOCKED_CAMERA_TEXT in prompt, camera == node.LOCK_CAMERA)
                self.assertEqual("CAMERA PERMISSION" in prompt, camera == node.ALLOW_CAMERA)
                self.assertTrue(prompt.endswith("The subject walks."))


class ShotPolicyTests(unittest.TestCase):
    def test_direct_requests_for_cuts_are_allowed(self):
        for prompt in ["Cut to a close-up.", "Use two shots.", "A montage of the city.",
                       "[Shot 1] Walk. [Shot 2] Run.", "Cross-fade into the next scene.",
                       "컷 전환을 넣어줘.", "두 개의 장면으로 만들어줘.", "3컷으로 구성해줘.",
                       "첫 장면은 전경, 두 번째 샷은 얼굴.", "장면 2: 집 안.", "페이드 아웃으로 끝내줘."]:
            with self.subTest(prompt=prompt):
                self.assertEqual(node.shot_policy(prompt, node.AUTO_SHOTS)[0], "")
                self.assertFalse(node.shot_policy(prompt, node.AUTO_SHOTS)[2])

    def test_negations_dialogue_and_camera_motion_do_not_request_cuts(self):
        for prompt in ["A person walks while the camera tracks them.", "No cuts or scene transitions.",
                       "Do not cut to another view.", "Avoid jump cuts.", "No multiple shots.",
                       "컷 전환 없이 인물을 따라가.", "장면 전환을 하지 말아줘.", "컷 전환을 요청하지 않았어.",
                       'The person says "cut to the chase" and walks.', "They say 'I'm ready for a montage' calmly.",
                       "카메라가 다가가며 클로즈업한다.", "첫 프레임에서 마지막 프레임으로 자연스럽게 움직여."]:
            with self.subTest(prompt=prompt):
                prefix, _, continuous = node.shot_policy(prompt, node.AUTO_SHOTS)
                self.assertIn(node.SINGLE_SHOT_TEXT, prefix)
                self.assertTrue(continuous)

    def test_existing_gemma_single_shot_instruction_is_not_duplicated(self):
        prompt = node.SINGLE_SHOT_TEXT + " The subject walks."
        self.assertEqual(node.shot_policy(prompt, node.AUTO_SHOTS)[0], "")
        self.assertTrue(node.shot_policy(prompt, node.AUTO_SHOTS)[2])

    def test_manual_override_handles_ambiguous_phrasing(self):
        self.assertTrue(node.shot_policy("Cut to a close-up.", node.ONE_SHOT)[2])
        self.assertFalse(node.shot_policy("The subject walks.", node.ALLOW_CUTS)[2])


if __name__ == "__main__":
    unittest.main()
