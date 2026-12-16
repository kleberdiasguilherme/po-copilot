// Par estatico de entrada e saida para a home (US-037): mostra o resultado sem
// chamar a API. Curto e no formato real do UserStory, sem inventar requisito
// que a entrada nao deu (nada de SLA, plataforma ou formato de arquivo).

import type { UserStory } from "./user-story/types";

export const EXAMPLE_INPUT =
  "Finance managers can't export the monthly report, so they copy numbers by hand into a spreadsheet before the board meeting.";

export const EXAMPLE_OUTPUT: Pick<
  UserStory,
  "title" | "as_a" | "i_want" | "so_that" | "acceptance_criteria"
> = {
  title: "Export the monthly report",
  as_a: "finance manager",
  i_want: "to export the monthly report",
  so_that: "I can prepare the board meeting without copying numbers by hand",
  acceptance_criteria: [
    {
      scenario: "Export a closed month",
      given: ["the monthly report for a closed month is open"],
      when: ["I choose to export it"],
      then: ["I receive a file with the same figures shown on screen"],
    },
    {
      scenario: "Month without data",
      given: ["the selected month has no recorded figures"],
      when: ["I choose to export it"],
      then: ["I am told there is nothing to export", "no empty file is generated"],
    },
  ],
};
