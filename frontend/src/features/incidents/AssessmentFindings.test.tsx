import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { completedAssessment } from '../../../tests/support/assessments';
import { detail, first } from '../../../tests/support/incidents';
import { parseAssessment } from './assessment';
import { AssessmentFindings } from './AssessmentFindings';
import type { IncidentDetail } from './model';

vi.mock('./AIReview', () => ({ AIReview: () => null }));

const incident: IncidentDetail = { ...detail, status: 'submitted' };

describe('archived AI assessment indicator semantics', () => {
  it('does not reinterpret archived credentials_entered as the new question', async () => {
    const user = userEvent.setup();
    const archived = {
      ...completedAssessment,
      result: {
        ...completedAssessment.result,
        assessment: {
          ...completedAssessment.result.assessment,
          triage: {
            ...completedAssessment.result.assessment.triage,
            indicator_probabilities: {
              clicked_suspicious_link: 0.8,
              credentials_entered: 0.6,
            },
          },
        },
      },
    };
    render(
      <AssessmentFindings
        data={parseAssessment(archived, first.id)}
        version="test"
        incident={incident}
        onChanged={vi.fn()}
      />,
    );
    const newQuestion = screen.getByText('Password or authentication code entered');
    expect(within(newQuestion.parentElement!).getByText('Not scored')).toBeVisible();
    await user.click(screen.getByText('Legacy model signals'));
    expect(screen.getByText('Credentials entered into a suspicious form')).toBeVisible();
    expect(screen.getByText('60.0%')).toBeVisible();
  });

  it('shows current scores under the new questions', () => {
    render(
      <AssessmentFindings
        data={parseAssessment(completedAssessment, first.id)}
        version="current"
        incident={incident}
        onChanged={vi.fn()}
      />,
    );
    const currentQuestion = screen.getByText('Password or authentication code entered');
    expect(within(currentQuestion.parentElement!).getByText('2.0%')).toBeVisible();
    expect(screen.queryByText('Legacy model signals')).not.toBeInTheDocument();
  });
});

describe('Kev recommendation threshold at 50%', () => {
  function showRecommendation(score: number, suggested: 'phishing' | null) {
    const assessment = {
      ...completedAssessment,
      result: {
        ...completedAssessment.result,
        assessment: {
          ...completedAssessment.result.assessment,
          triage: {
            ...completedAssessment.result.assessment.triage,
            suggested_category: suggested,
            category_probabilities: {
              phishing: score,
              malware: Number((0.8 - score).toFixed(2)),
              other: 0.2,
            },
          },
        },
      },
    };

    render(
      <AssessmentFindings
        data={parseAssessment(assessment, first.id)}
        version="threshold-test"
        incident={incident}
        onChanged={vi.fn()}
      />,
    );
  }

  it('explains abstention below 50%', () => {
    showRecommendation(0.49, null);
    expect(screen.getByRole('heading', { name: 'No recommendation' })).toBeVisible();
    expect(
      screen.getByText(/below the provisional 50% suggestion threshold/),
    ).toBeVisible();
  });

  it.each([0.5, 0.55])('displays a saved recommendation at %s', (score) => {
    showRecommendation(score, 'phishing');
    expect(
      screen.getByRole('heading', { name: 'Phishing / social engineering' }),
    ).toBeVisible();
    expect(screen.getByText(/An analyst must confirm or correct/)).toBeVisible();
  });

  it('preserves historical abstention at 55%', () => {
    showRecommendation(0.55, null);
    expect(screen.getByRole('heading', { name: 'No recommendation' })).toBeVisible();
    expect(screen.getByText(/not a recommendation/)).toBeVisible();
  });
});

const experimental = {
  schema_version: '1.0',
  stage: 1,
  label: 'experimental',
  risk_level: 'R0',
  measures: [],
  research_only: true,
  production_eligible: false,
  verified_intake_pairs: 0,
  format: 'cyberguard-research-deep-plus-v1',
  model: 'answerdotai/ModernBERT-large',
  revision: '45bb4654a4d5aaff24dd11d4781fa46d39bf8c13',
  weights_sha256: 'a'.repeat(64),
  seed: 42,
  rank: 0,
  yes_score: 0.85,
  historical_validation_threshold: 0.7,
  experimental_label: 'Yes',
};

function withDisclosure(disclosure: unknown) {
  return {
    ...completedAssessment,
    result: {
      ...completedAssessment.result,
      assessment: { ...completedAssessment.result.assessment, disclosure },
    },
  };
}

describe('active ModernBERT disclosure', () => {
  it.each([
    [experimental, 'ModernBERT-large + Regularized Deep+ · seed 42'],
    [
      { ...experimental, format: 'cyberguard-research-qv-v1', rank: 16 },
      'ModernBERT-large + LoRA rank 16 · seed 42',
    ],
  ] as const)(
    'shows persisted model identity, score and advisory restriction',
    (prediction, name) => {
      render(
        <AssessmentFindings
          data={parseAssessment(withDisclosure(prediction), first.id)}
          version="experimental"
          incident={incident}
          onChanged={vi.fn()}
        />,
      );
      const section = screen.getByRole('region', { name: 'Data disclosure assessment' });
      expect(within(section).getByText(name)).toBeVisible();
      expect(within(section).getByText('Yes')).toBeVisible();
      expect(within(section).getByText('0.8500')).toBeVisible();
      expect(
        within(section).getByText('Experimental — analyst review required'),
      ).toBeVisible();
      expect(
        within(section).getByText('Not assigned — no validated risk thresholds'),
      ).toBeVisible();
    },
  );

  it('keeps a below-threshold score visibly below the cutoff', () => {
    const prediction = {
      ...experimental,
      yes_score: 0.69999,
      experimental_label: 'Potentially',
    };
    render(
      <AssessmentFindings
        data={parseAssessment(withDisclosure(prediction), first.id)}
        version="boundary"
        incident={incident}
        onChanged={vi.fn()}
      />,
    );
    const section = within(
      screen.getByRole('region', { name: 'Data disclosure assessment' }),
    );
    expect(section.getByText('Potentially')).toBeVisible();
    expect(section.getByText('0.69999')).toBeVisible();
    expect(section.getByText('0.7')).toBeVisible();
  });

  it.each([
    { experimental_label: 'Potentially' },
    { rank: 16 },
    { risk_level: 'R3' },
    { weights_sha256: 'invalid' },
    { production_eligible: true },
    { format: 'cyberguard-research-qv-v1', rank: 16, seed: 46 },
  ])('rejects invalid experimental metadata', (change) => {
    expect(() =>
      parseAssessment(withDisclosure({ ...experimental, ...change }), first.id),
    ).toThrow();
  });

  it('shows abstention without inventing a prediction', () => {
    render(
      <AssessmentFindings
        data={parseAssessment(
          withDisclosure({ label: 'not_scored', reason: 'outside_scope' }),
          first.id,
        )}
        version="skipped"
        incident={incident}
        onChanged={vi.fn()}
      />,
    );
    expect(screen.getByText(/outside disclosure screening scope/)).toBeVisible();
    expect(screen.queryByText('Predicted historical class')).not.toBeInTheDocument();
  });
});
